"""Turn the text of plan table cells into clean values."""

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime

from ..ingest.parse import public_text, reference_key
from .grid import squeeze

SECTIONS = {
    "WORKS": "CW",
    "GOODS": "GO",
    "NONCONSULTINGSERVICES": "NC",
    "CONSULTINGFIRMS": "CS",
    "INDIVIDUALCONSULTANTS": "CS",
}
STATUSES = {
    squeeze(name): name
    for name in (
        "Pending Implementation",
        "Under Review",
        "Under Implementation",
        "Signed",
        "Completed",
        "Canceled",
        "Terminated",
    )
}
# In the order they happen. Consultant services use different stages from goods and works.
STAGES = {
    squeeze(name): name
    for name in (
        "Draft Pre-qualification Documents",
        "Prequalification Evaluation Report",
        "Terms of Reference",
        "Expression of Interest Notice",
        "Short List and Draft Request for Proposals",
        "Draft Bidding Document / Justification",
        "Specific Procurement Notice / Invitation",
        "Bidding Documents as Issued",
        "Request for Proposals as Issued",
        "Invitation to Identified / Selected Consultant",
        "Proposal Submission / Opening / Minutes",
        "Opening of Technical Proposals / Minutes",
        "Evaluation of Technical Proposal",
        "Bid Evaluation Report and Recommendation for Award",
        "Combined Evaluation Report and Draft Negotiated Contract",
        "Draft Negotiated Contract",
        "Signed Contract",
        "Contract Completion",
    )
}
SIGNED, COMPLETION = "Signed Contract", "Contract Completion"
WORD_BEFORE, WORD_AFTER = re.compile(r"[^\W\d_]+$"), re.compile(r"^[^\W\d_]+")


@dataclass
class Entry:
    reference: str
    reference_key: str
    description: str | None
    category: str | None
    review_type: str | None
    method: str | None
    market_approach: str | None
    estimated_usd: float | None
    actual_usd: float | None
    status: str
    planned_signing: date | None
    actual_signing: date | None
    planned_completion: date | None
    actual_completion: date | None
    stages: dict[str, dict[str, str]]


def count_words(descriptions: list[str]) -> Counter:
    words: Counter = Counter()
    for description in descriptions:
        words.update(re.findall(r"[^\W\d_]+", description.lower()))
    return words


def join_lines(value: str, words: Counter) -> str:
    """Rejoin text that a narrow column broke anywhere, even inside words.

    Nothing marks whether a break fell between two words, so this picks the reading that is more
    common in the descriptions we already hold.
    """
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    result = lines[0] if lines else ""
    for line in lines[1:]:
        before, after = WORD_BEFORE.search(result), WORD_AFTER.search(line)
        if before and after:
            first, second = before[0].lower(), after[0].lower()
            one_word = words[first + second] >= min(words[first], words[second])
            result += line if one_word else f" {line}"
        elif result[-1] in "-/(" or line[0] in ".,;:)-" or (result[-1] + line[0]).isdigit():
            result += line
        else:
            result += f" {line}"
    return result


def read_date(value: str) -> date | None:
    try:
        return datetime.strptime(squeeze(value), "%Y-%m-%d").date()
    except ValueError:
        return None


def read_amount(value: str) -> float | None:
    """Plans write 0.00 for "not known yet"."""
    try:
        return float(squeeze(value).replace(",", "")) or None
    except ValueError:
        return None


def split_reference(value: str) -> tuple[str, str]:
    """The first column holds "reference / description"."""
    parts = re.split(r"\s/\s", value, maxsplit=1)
    if len(parts) == 1:
        parts = value.split("/", 1)
    reference = re.sub(r"\s*\n\s*", "", parts[0]).strip()
    return reference, parts[1] if len(parts) == 2 else ""


def read_entry(section: str | None, cells: dict[str, str], words: Counter) -> Entry | None:
    """None for blank rows and for hand-made tables, which have no status."""
    first = next((v for k, v in cells.items() if k.startswith("ActivityReference")), "")
    reference, description = split_reference(first)
    key = reference_key(reference)
    status = STATUSES.get(squeeze(cells.get("ProcessStatus", "")))
    if not key or not status:
        return None
    stages: dict[str, dict[str, str]] = {}
    for column, value in cells.items():
        name, _, kind = column.partition("|")
        if kind and name in STAGES and (day := read_date(value)):
            stages.setdefault(STAGES[name], {})[kind.lower()] = day.isoformat()

    def when(stage: str, kind: str) -> date | None:
        value = stages.get(stage, {}).get(kind)
        return date.fromisoformat(value) if value else None

    def clean(column: str) -> str | None:
        return public_text(join_lines(cells.get(column, ""), words))

    return Entry(
        reference=reference,
        reference_key=key,
        description=public_text(join_lines(description, words)),
        category=SECTIONS.get(section or ""),
        review_type=clean("ReviewType"),
        method=clean("Method"),
        market_approach=clean("MarketApproach"),
        estimated_usd=read_amount(cells.get("EstimatedAmount(US$)", "")),
        actual_usd=read_amount(cells.get("ActualAmount(US$)", "")),
        status=status,
        planned_signing=when(SIGNED, "planned"),
        actual_signing=when(SIGNED, "actual"),
        planned_completion=when(COMPLETION, "planned"),
        actual_completion=when(COMPLETION, "actual"),
        stages=stages,
    )
