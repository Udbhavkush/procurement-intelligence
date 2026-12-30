"""Compare a draft tender with what similar tenders and planned purchases looked like.

These are benchmarks, not rules: each check states the numbers behind it.
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from sqlalchemy import Connection, text

from .warnings import money

MIN_SIMILAR = 20
# Older tenders followed the procurement rules that applied before July 2016.
SINCE = date(2017, 1, 1)
SIMILAR_SIZE = 2
CANCELED_GAP = 0.1

WINDOW = """
    SELECT count(*) AS similar,
           percentile_cont(ARRAY[0.25, 0.5]) WITHIN GROUP (ORDER BY deadline - first_notice_date)
               AS days
    FROM tender
    WHERE method = :method AND procurement_group = :category
      AND deadline > first_notice_date AND first_notice_date >= :since
"""
ESTIMATE = """
    SELECT count(*) AS similar,
           percentile_cont(ARRAY[0.05, 0.5, 0.95]) WITHIN GROUP (ORDER BY estimated_usd)::float[]
               AS amounts
    FROM plan_item
    WHERE method = :method AND category = :category AND estimated_usd IS NOT NULL
"""
# Purchases canceled within two years of being planned. It leaves out those already decided when
# they first appeared, and those whose plans stop before two years without saying what happened.
CANCELED = """
    SELECT count(*) AS similar, avg(canceled::int)::float AS share,
           count(*) FILTER (WHERE near) AS similar_size,
           (avg(canceled::int) FILTER (WHERE near))::float AS share_of_size
    FROM (
        SELECT coalesce(canceled_on <= first_published + INTERVAL '2 years'
                        AND status = 'Canceled', false) AS canceled,
               coalesce(estimated_usd BETWEEN CAST(:amount AS numeric) / :size
                                AND CAST(:amount AS numeric) * :size, false) AS near
        FROM plan_item
        WHERE method = :method AND category = :category
          AND first_status IN ('Pending Implementation', 'Under Review', 'Under Implementation')
          AND first_published < current_date - INTERVAL '2 years'
          AND (status IN ('Canceled', 'Signed', 'Completed', 'Terminated')
               OR published_on > first_published + INTERVAL '2 years')
    ) decided
"""


@dataclass
class Check:
    name: str
    result: Literal["ok", "look", "info", "unknown"]
    message: str


def check_window(days: int | None, similar: int, typical: list[float] | None) -> Check:
    name = "Time for bidders"
    if similar < MIN_SIMILAR or not typical:
        return Check(name, "unknown", "Too few similar tenders to compare with.")
    low, middle = typical
    basis = f"The typical window is {middle:.0f} days, across {similar:,} similar tenders."
    if days is None:
        return Check(name, "unknown", f"Add a notice date and a bid deadline to check. {basis}")
    if days < low:
        return Check(name, "look", f"{days} days is shorter than most allow. {basis}")
    return Check(name, "ok", f"{days} days is in line with similar tenders. {basis}")


def check_estimate(amount: float | None, similar: int, typical: list[float] | None) -> Check:
    name = "Size for this method"
    if similar < MIN_SIMILAR or not typical:
        return Check(name, "unknown", "Too few planned purchases to compare with.")
    low, middle, high = typical
    basis = (
        f"Half of {similar:,} purchases planned with this method were under {money(middle)}, and "
        f"19 in 20 were under {money(high)}."
    )
    if amount is None:
        return Check(name, "unknown", f"Add an estimated cost to check. {basis}")
    if amount > high:
        text = f"{money(amount)} is unusually large, so check that the method allows it. {basis}"
        return Check(name, "look", text)
    if amount < low:
        text = f"{money(amount)} is unusually small: a simpler method may be enough. {basis}"
        return Check(name, "look", text)
    return Check(name, "ok", f"{money(amount)} is within the usual range. {basis}")


def check_canceled(
    similar: int, share: float | None, similar_size: int, share_of_size: float | None
) -> Check:
    name = "Chance of being canceled"
    if similar < MIN_SIMILAR:
        return Check(name, "unknown", "Too few past purchases to compare with.")
    message = f"{share:.0%} of {similar:,} purchases like this were canceled within two years."
    if similar_size >= MIN_SIMILAR:
        message += f" Among the {similar_size:,} of similar cost, it was {share_of_size:.0%}."
        if share_of_size >= share + CANCELED_GAP:
            return Check(name, "look", message)
    # Even a usual rate can be high, so this is never marked as fine.
    return Check(name, "info", message)


def check_tender(
    conn: Connection, method: str, category: str, days: int | None, amount: float | None
) -> list[Check]:
    values = {"method": method, "category": category}
    window = conn.execute(text(WINDOW), {**values, "since": SINCE}).one()
    estimate = conn.execute(text(ESTIMATE), values).one()
    canceled = conn.execute(text(CANCELED), {**values, "amount": amount, "size": SIMILAR_SIZE})
    return [
        check_window(days, window.similar, window.days),
        check_estimate(amount, estimate.similar, estimate.amounts),
        check_canceled(*canceled.one()),
    ]
