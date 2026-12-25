"""Describe a tender using only what was known on the day its notice was published.

Left out because they would leak later knowledge: the contract amount and supplier, the project's
current status, and its closing date, which is often revised.
"""

from bisect import bisect_left
from collections import defaultdict
from datetime import date

import numpy as np
import pandas as pd
from sqlalchemy import Connection, text

CATEGORICAL = [
    "method",
    "procurement_group",
    "country_code",
    "region",
    "lending_instrument",
    "environmental_category",
    "es_risk_rating",
]
HISTORY = {
    "project": ["project_id"],
    "country_method": ["country_code", "method"],
    "country": ["country_code"],
}
NUMERIC = [
    "bid_window_days",
    "notice_month",
    "log_commitment",
    "project_age_days",
    "description_length",
    "readvertised",
    "several_lots",
    *[f"{name}_{stat}" for name in HISTORY for stat in ("past_log_days", "past_count")],
]
READVERTISED = r"re-?\s?(?:advert|tender|bid|launch|issue)|relance"
LOTS = r"\blots?\b"
RECENT_EVENTS = 50

TENDERS = """
    SELECT t.tender_id, t.project_id, t.description, t.method, t.procurement_group,
           t.first_notice_date AS notice_date, first.deadline, t.first_signing_date AS signed_date,
           t.duration_days, t.duration_status, p.country_code, p.region, p.lending_instrument,
           p.environmental_category, p.es_risk_rating, p.commitment_usd, p.approval_date,
           p.global_practice
    FROM tender t
    JOIN project p USING (project_id)
    -- A later notice can extend the deadline, which was not known at the start.
    JOIN LATERAL (
        SELECT n.deadline FROM notice n
        WHERE n.project_id = t.project_id AND n.reference_key = t.reference_key
          AND n.notice_date = t.first_notice_date
        ORDER BY n.notice_id LIMIT 1
    ) first ON true
    WHERE t.duration_status IN ('usable', 'no_contract')
    -- Row order changes which rows each tree samples, so a fixed order makes training repeatable.
    ORDER BY t.project_id, t.reference_key
"""


def load_tenders(conn: Connection) -> pd.DataFrame:
    frame = pd.DataFrame(conn.execute(text(TENDERS)).mappings().all())
    for column in ("notice_date", "deadline", "signed_date", "approval_date"):
        frame[column] = pd.to_datetime(frame[column])
    frame["commitment_usd"] = frame["commitment_usd"].astype(float)
    return frame


def load_governance(conn: Connection) -> pd.DataFrame:
    rows = conn.execute(text("SELECT country_code, year, indicator, value FROM governance")).all()
    table = pd.DataFrame(rows, columns=["country_code", "year", "indicator", "value"])
    return table.pivot(index=["country_code", "year"], columns="indicator", values="value")


def finished(tenders: pd.DataFrame, by: date | pd.Timestamp) -> pd.DataFrame:
    """Tenders with a believable duration whose contract was signed before a date."""
    done = tenders["duration_status"].eq("usable") & (tenders["signed_date"] < pd.Timestamp(by))
    return tenders[done]


def add_history(tenders: pd.DataFrame, past: pd.DataFrame) -> pd.DataFrame:
    """Typical past durations, counting only contracts signed before each notice date."""
    result = {}
    log_days = np.log1p(past["duration_days"].to_numpy(dtype=float))
    for name, keys in HISTORY.items():
        events = defaultdict(list)
        for key, signed, value in zip(
            past[keys].itertuples(index=False, name=None),
            past["signed_date"],
            log_days,
            strict=True,
        ):
            events[key].append((signed, value))
        for group in events.values():
            group.sort()
        medians, counts = [], []
        for key, day in zip(
            tenders[keys].itertuples(index=False, name=None), tenders["notice_date"], strict=True
        ):
            group = events.get(key, [])
            known = bisect_left(group, (day,))
            recent = [value for _, value in group[max(0, known - RECENT_EVENTS) : known]]
            medians.append(np.median(recent) if recent else np.nan)
            counts.append(known)
        result[f"{name}_past_log_days"] = medians
        result[f"{name}_past_count"] = counts
    return pd.DataFrame(result, index=tenders.index)


def build(tenders: pd.DataFrame, past: pd.DataFrame, governance: pd.DataFrame) -> pd.DataFrame:
    description = tenders["description"].fillna("")
    numbers = pd.DataFrame(
        {
            "bid_window_days": (tenders["deadline"] - tenders["notice_date"]).dt.days,
            "notice_month": tenders["notice_date"].dt.month,
            "log_commitment": np.log1p(tenders["commitment_usd"]),
            "project_age_days": (tenders["notice_date"] - tenders["approval_date"]).dt.days,
            "description_length": description.str.len(),
            "readvertised": description.str.contains(READVERTISED, case=False).astype(int),
            "several_lots": description.str.contains(LOTS, case=False).astype(int),
        },
        index=tenders.index,
    )
    # Governance scores for a year are published during the next one.
    keys = pd.MultiIndex.from_arrays([tenders["country_code"], tenders["notice_date"].dt.year - 2])
    scores = governance.reindex(keys).set_index(tenders.index)
    categories = tenders[CATEGORICAL].astype(object).where(tenders[CATEGORICAL].notna(), "unknown")
    return pd.concat([categories, numbers, add_history(tenders, past), scores], axis=1)
