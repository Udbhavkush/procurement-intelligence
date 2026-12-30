"""Early warnings for one project, from its procurement plans, contracts and progress reports.

A plan says how things stood on the day it was published, so lateness is measured to that day and
never to today. Each warning keeps the purchase and plan it rests on.
"""

import re
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import Connection, text

from ..answers.conflicts import FIRST_POSITIVE, SCALE

OPEN = ("Pending Implementation", "Under Review", "Under Implementation")
MIN_SIMILAR = 20
# After this long, the plan has more likely been left out of date than the purchase kept waiting.
FORGOTTEN_DAYS = 730
OVER_ESTIMATE = 1.2
# Share of all their words that two descriptions must have in common.
SAME_PURCHASE = 0.75
MIN_WORDS = 4
MIN_ITEMS = 10
SHOWN = 5

ITEMS = """
    SELECT i.reference, i.reference_key, i.description, i.category, i.method, i.status,
           i.estimated_usd::float AS estimated_usd, i.published_on, i.first_published,
           i.planned_signing, i.first_planned_signing, i.canceled_on, i.pdf_url,
           coalesce(c.signed, i.actual_signing) AS signed,
           coalesce(c.amount_usd, i.actual_usd)::float AS amount_usd,
           s.late_limit, s.similar
    FROM plan_item i
    LEFT JOIN (
        SELECT project_id, reference_key, min(signing_date) AS signed, sum(amount_usd) AS amount_usd
        FROM contract GROUP BY project_id, reference_key
    ) c USING (project_id, reference_key)
    LEFT JOIN (
        -- How late the slowest quarter of similar purchases were signed.
        SELECT category, method, count(*) AS similar,
               percentile_cont(0.75) WITHIN GROUP (ORDER BY actual_signing - first_planned_signing)
                   AS late_limit
        FROM plan_item WHERE actual_signing IS NOT NULL AND first_planned_signing IS NOT NULL
        GROUP BY category, method HAVING count(*) >= :min_similar
    ) s USING (category, method)
    WHERE i.project_id = :project
    ORDER BY i.reference_key
"""
CANCELED_SHARES = """
    SELECT percentile_cont(0.75) WITHIN GROUP (ORDER BY share) FROM (
        SELECT avg((status = 'Canceled')::int) AS share FROM plan_item
        GROUP BY project_id HAVING count(*) >= :min_items
    ) projects
"""
RATINGS = """
    SELECT DISTINCT ON (r.dimension) r.dimension, r.rated_on, r.value,
           lag(r.value) OVER (PARTITION BY r.dimension ORDER BY r.rated_on) AS previous
    FROM rating r WHERE r.project_id = :project AND r.source = 'ISR'
      AND r.dimension IN ('objective_progress', 'implementation_progress')
    ORDER BY r.dimension, r.rated_on DESC
"""
RATED = {
    "objective_progress": "progress towards the project's goal",
    "implementation_progress": "implementation progress",
}


@dataclass
class Case:
    """One purchase behind a warning."""

    reference: str
    description: str | None
    detail: str
    plan_date: date
    pdf_url: str | None


@dataclass
class Warning:
    kind: str
    serious: bool
    title: str
    explanation: str
    count: int = 0
    cases: list[Case] = field(default_factory=list)


def similarity(first: str, second: str) -> float:
    a, b = set(re.findall(r"\w+", first.lower())), set(re.findall(r"\w+", second.lower()))
    return len(a & b) / max(1, len(a | b))


def same_reference(first: str, second: str) -> bool:
    """Whether two reference keys differ only by a stray letter or two typed at the front."""
    short, long = sorted((first, second), key=len)
    extra = long.removesuffix(short)
    return long.endswith(short) and len(extra) <= 2 and (not extra or extra.isalpha())


def money(value: float) -> str:
    return f"${value / 1e6:.1f}M" if value >= 1e6 else f"${value:,.0f}"


def case(item: dict, detail: str) -> Case:
    return Case(
        item["reference"], item["description"], detail, item["published_on"], item["pdf_url"]
    )


def grouped(kind: str, title: str, explanation: str, found: list[tuple], serious: bool) -> list:
    """One warning for all purchases with the same problem, worst first."""
    if not found:
        return []
    found.sort(key=lambda pair: -pair[0])
    cases = [c for _, c in found[:SHOWN]]
    return [Warning(kind, serious, title, explanation, len(found), cases)]


def unsigned(items: list[dict]) -> list[Warning]:
    late, forgotten = [], []
    for item in items:
        planned = item["first_planned_signing"]
        if item["status"] not in OPEN or item["signed"] or not planned:
            continue
        days = (item["published_on"] - planned).days
        if days > FORGOTTEN_DAYS:
            detail = f"Planned for {planned:%-d %b %Y}, still marked {item['status'].lower()}"
            forgotten.append((days, case(item, detail)))
        elif item["late_limit"] is not None and days > max(0, item["late_limit"]):
            detail = f"{days} days past its original signing date of {planned:%-d %b %Y}"
            late.append((days, case(item, detail)))
    return [
        *grouped(
            "unsigned",
            "Contracts not signed on time",
            "When the plan was published, these were already later than most similar purchases.",
            late,
            serious=True,
        ),
        *grouped(
            "forgotten",
            "Plan entries that look out of date",
            "These are over two years late and still open. They were probably dropped without the "
            "plan being updated.",
            forgotten,
            serious=False,
        ),
    ]


def signed_late(items: list[dict]) -> list[Warning]:
    found = []
    for item in items:
        planned, signed, limit = item["first_planned_signing"], item["signed"], item["late_limit"]
        if planned and signed and limit is not None:
            days = (signed - planned).days
            if days > max(0, limit):
                detail = f"Signed {days} days after its original date; usual limit {limit:.0f}"
                found.append((days, case(item, detail)))
    return grouped(
        "signed_late",
        "Contracts signed later than usual",
        "Similar purchases rarely took this long compared with their original plan.",
        found,
        serious=False,
    )


def over_estimate(items: list[dict]) -> list[Warning]:
    found = []
    for item in items:
        estimate, amount = item["estimated_usd"], item["amount_usd"]
        if estimate and amount and amount > estimate * OVER_ESTIMATE:
            detail = f"{money(amount)} against an estimate of {money(estimate)}"
            found.append((amount - estimate, case(item, detail)))
    return grouped(
        "over_estimate",
        "Contracts well above their estimate",
        "The signed value is more than 20% above the plan's estimate.",
        found,
        serious=False,
    )


def planned_again(items: list[dict]) -> list[Warning]:
    """Canceled purchases that reappear under a new reference. Nothing links them officially."""
    found = []
    for old in items:
        if not old["canceled_on"] or len((old["description"] or "").split()) < MIN_WORDS:
            continue
        # The replacement can appear in the same plan that cancels the first attempt.
        later = [
            new
            for new in items
            if new["first_published"] >= old["canceled_on"]
            and not same_reference(new["reference_key"], old["reference_key"])
            and new["category"] == old["category"]
            and len((new["description"] or "").split()) >= MIN_WORDS
            and similarity(new["description"], old["description"]) >= SAME_PURCHASE
        ]
        if later:
            new = min(later, key=lambda item: item["first_published"])
            detail = f"Canceled, then {new['reference']} appeared with a similar description"
            found.append((old["estimated_usd"] or 0, case(old, detail)))
    return grouped(
        "planned_again",
        "Purchases that may have been tendered again",
        "Matched by description only, so check them before relying on this.",
        found,
        serious=False,
    )


def many_canceled(items: list[dict], usual_limit: float | None) -> list[Warning]:
    if len(items) < MIN_ITEMS or usual_limit is None:
        return []
    canceled = sum(item["status"] == "Canceled" for item in items)
    share = canceled / len(items)
    if share <= usual_limit:
        return []
    return [
        Warning(
            "many_canceled",
            True,
            f"{share:.0%} of planned purchases were canceled",
            f"Three quarters of projects in the focus countries cancel {usual_limit:.0%} or fewer.",
            canceled,
        )
    ]


def ratings(rows: list[dict]) -> list[Warning]:
    found = []
    for row in rows:
        value, previous = row["value"], row["previous"]
        if value not in SCALE:
            continue
        fell = previous in SCALE and SCALE.index(value) < SCALE.index(previous)
        low = SCALE.index(value) < FIRST_POSITIVE
        if fell or low:
            change = f"down from {previous}" if fell else "on the unsatisfactory side of the scale"
            found.append(
                Warning(
                    "rating",
                    low,
                    f"{value} {RATED[row['dimension']]}",
                    f"The last progress report, dated {row['rated_on']:%-d %b %Y}, is {change}.",
                )
            )
    return found


def find_warnings(conn: Connection, project_id: str) -> dict:
    values = {"project": project_id, "min_similar": MIN_SIMILAR}
    items = [dict(row) for row in conn.execute(text(ITEMS), values).mappings()]
    limit = conn.scalar(text(CANCELED_SHARES), {"min_items": MIN_ITEMS})
    rated = [dict(r) for r in conn.execute(text(RATINGS), {"project": project_id}).mappings()]
    warnings = [
        *ratings(rated),
        *many_canceled(items, limit),
        *unsigned(items),
        *signed_late(items),
        *over_estimate(items),
        *planned_again(items),
    ]
    statuses: dict[str, int] = {}
    for item in items:
        statuses[item["status"]] = statuses.get(item["status"], 0) + 1
    return {
        "plan_date": max((item["published_on"] for item in items), default=None),
        "purchases": len(items),
        "statuses": statuses,
        "warnings": sorted(warnings, key=lambda w: not w.serious),
    }
