"""Load structured records. Every step can be rerun safely."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import httpx
from sqlalchemy import Connection, Engine, delete, func, select, text, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ..config import FOCUS_COUNTRIES, Settings
from ..db import record_run, upsert
from ..models import Contract, Governance, Notice, Project, Rating, Supplier, Tender
from . import parse, worldbank

TENDER_NOTICES = (
    "Invitation for Bids",
    "Request for Expression of Interest",
    "Invitation for Prequalification",
)
INDICATORS = {
    3: [f"GOV_WGI_{code}.EST" for code in ("CC", "GE", "PV", "RL", "RQ", "VA")],
    2: [f"IQ.CPA.{code}.XQ" for code in ("PROP", "PADM", "TRAN", "FINQ", "IRAI")],
}
RATING_DIMENSIONS = {
    "Outcome": "outcome",
    "Quality at Entry": "quality_at_entry",
    "Quality of Supervision": "quality_of_supervision",
    "Bank Performance": "bank_performance",
    "M&E Quality": "monitoring_quality",
}
MIN_SNAPSHOT_SHARE = 0.95


class SuspiciousSnapshot(RuntimeError):
    pass


def in_scope(raw: dict) -> bool:
    """Contracts for the focus countries (any sector) and health projects anywhere."""
    return (
        raw["Borrower Country / Economy"].strip() in FOCUS_COUNTRIES
        or "health" in raw["Project Global Practice"].lower()
    )


def check_snapshot(name: str, old: int, new: int) -> None:
    """Refuse a snapshot that shrank sharply: a broken download must not delete good data."""
    if new < old * MIN_SNAPSHOT_SHARE:
        raise SuspiciousSnapshot(f"{name}: {new} rows, but {old} are already loaded")


def load_projects(engine: Engine) -> None:
    with record_run(engine, "projects") as details, worldbank.make_client() as client:
        projects = worldbank.fetch_projects(client)
        # Some records are empty shells: an ID with no name or country.
        rows = [parse.project_row(p) for p in projects if p.get("project_name")]
        details["empty_records"] = len(projects) - len(rows)
        with engine.begin() as conn:
            details["rows"] = upsert(conn, Project.__table__, rows)


def fill_projects(conn: Connection, stubs: list[dict]) -> None:
    """Use contract data for projects the projects API omits, without replacing its details."""
    stmt = pg_insert(Project)
    new = stmt.excluded
    name = func.coalesce(func.nullif(Project.name, Project.project_id), new.name)
    gaps = {
        c: func.coalesce(getattr(Project, c), new[c]) for c in ("country", "country_code", "region")
    }
    conn.execute(
        stmt.on_conflict_do_update(index_elements=["project_id"], set_={"name": name, **gaps}),
        stubs,
    )


def store_contracts(conn: Connection, source: str, raw_rows: list[dict]) -> dict:
    rows, suppliers, practices, stubs = [], {}, {}, {}
    for raw in raw_rows:
        row = parse.contract_row(raw, source)
        rows.append(row)
        suppliers[row["supplier_id"]] = {
            "supplier_id": row["supplier_id"],
            "name": parse.text(raw["Supplier"]) or "Unknown",
            "country": parse.text(raw["Supplier Country / Economy"]),
        }
        practices[row["project_id"]] = parse.text(raw["Project Global Practice"])
        stubs[row["project_id"]] = {
            "project_id": row["project_id"],
            "name": parse.text(raw["Project Name"]) or row["project_id"],
            "country": row["country"],
            "country_code": parse.country_code(
                raw["Borrower Country / Economy Code"], row["country"]
            ),
            "region": parse.text(raw["Region"]),
        }

    existing = set(
        conn.execute(
            select(Contract.contract_number, Contract.supplier_id).where(Contract.source == source)
        ).all()
    )
    check_snapshot(source, len(existing), len(rows))

    fill_projects(conn, list(stubs.values()))
    for pid, practice in practices.items():
        if practice:
            conn.execute(
                Project.__table__.update()
                .where(Project.project_id == pid)
                .values(global_practice=practice)
            )
    upsert(conn, Supplier.__table__, suppliers.values())
    upsert(conn, Contract.__table__, rows)
    gone = list(existing - {(r["contract_number"], r["supplier_id"]) for r in rows})
    for start in range(0, len(gone), 1000):
        conn.execute(
            delete(Contract).where(
                Contract.source == source,
                tuple_(Contract.contract_number, Contract.supplier_id).in_(
                    gone[start : start + 1000]
                ),
            )
        )
    return {"rows": len(rows), "removed": len(gone)}


def load_contracts(engine: Engine) -> None:
    folder = Settings().data_dir / "raw"
    with record_run(engine, "contracts") as details, worldbank.make_client() as client:
        for source, name in worldbank.CONTRACT_FILES.items():
            path = worldbank.download(client, source, name, folder)
            raw = [r for r in worldbank.read_csv(path) if in_scope(r)]
            with engine.begin() as conn:
                details[source] = store_contracts(conn, source, raw)


def store_notices(conn: Connection, project_id: str, rows: list[dict]) -> int:
    """Make the stored notices for one project match what the source now lists."""
    upsert(conn, Notice.__table__, rows)
    conn.execute(
        delete(Notice).where(
            Notice.project_id == project_id,
            Notice.notice_id.not_in([r["notice_id"] for r in rows]),
        )
    )
    return len(rows)


def load_notices(engine: Engine) -> None:
    with record_run(engine, "notices") as details, worldbank.make_client() as client:
        with engine.connect() as conn:
            projects = list(conn.scalars(select(Contract.project_id).distinct()))
            loaded = dict(
                conn.execute(
                    select(Notice.project_id, func.count()).group_by(Notice.project_id)
                ).all()
            )

        def fetch(project_id: str) -> list[dict] | None:
            try:
                raw = worldbank.fetch_notices(client, project_id)
            except (httpx.HTTPError, worldbank.IncompleteDownload):
                return None
            return [parse.notice_row(n) for n in raw]

        failed, total = [], 0
        with ThreadPoolExecutor(worldbank.FETCH_THREADS) as pool:
            for project_id, rows in zip(projects, pool.map(fetch, projects), strict=True):
                if rows is None or (not rows and loaded.get(project_id)):
                    failed.append(project_id)
                    continue
                with engine.begin() as conn:
                    total += store_notices(conn, project_id, rows)
        details.update(rows=total, projects=len(projects), failed=failed)
        if failed:
            raise worldbank.IncompleteDownload(f"Notices failed for {len(failed)} projects")


def load_ratings(engine: Engine) -> None:
    folder = Settings().data_dir / "raw"
    with record_run(engine, "ratings") as details, worldbank.make_client() as client:
        path = worldbank.download(client, *worldbank.RATINGS_FILE, folder)
        raw_rows = list(worldbank.read_csv(path))
        with engine.begin() as conn:
            known = set(conn.scalars(select(Project.project_id)))
            rows: dict[tuple, dict] = {}
            unknown = set()
            for raw in raw_rows:
                project_id, year = raw["Project ID"].strip(), raw["Evaluation FY"].strip()
                if project_id not in known:
                    unknown.add(project_id)
                    continue
                if not year.isdigit():
                    continue
                for column, dimension in RATING_DIMENSIONS.items():
                    value = parse.text(raw[column])
                    if not value or value.lower().startswith("not "):
                        continue
                    row = {
                        "project_id": project_id,
                        "source": raw["Evaluation Type"].strip(),
                        "dimension": dimension,
                        "rated_on": date(int(year), 6, 30),
                        "value": value,
                    }
                    rows[tuple(row.values())[:4]] = row
            sources = {r["source"] for r in rows.values()}
            old = conn.scalar(
                select(func.count()).select_from(Rating).where(Rating.source.in_(sources))
            )
            check_snapshot("ratings", old, len(rows))
            conn.execute(delete(Rating).where(Rating.source.in_(sources)))
            details["rows"] = upsert(conn, Rating.__table__, rows.values())
            details["unknown_projects"] = len(unknown)


def load_governance(engine: Engine) -> None:
    years = f"2010:{date.today().year}"
    with record_run(engine, "governance") as details, worldbank.make_client() as client:
        rows = [
            {
                "country_code": item["country"]["id"],
                "year": int(item["date"]),
                "indicator": code,
                "value": item["value"],
            }
            for source, codes in INDICATORS.items()
            for code in codes
            for item in worldbank.fetch_indicator(client, source, code, years)
            if item["value"] is not None and len(item["country"]["id"]) == 2
        ]
        with engine.begin() as conn:
            details["rows"] = upsert(conn, Governance.__table__, rows)


def store_tenders(conn: Connection) -> dict:
    notices = defaultdict(list)
    for notice in conn.execute(
        select(Notice)
        .where(
            Notice.notice_type.in_(TENDER_NOTICES),
            Notice.reference_key.is_not(None),
            Notice.notice_date.is_not(None),
        )
        .order_by(Notice.notice_date, Notice.notice_id)
        .with_only_columns(*Notice.__table__.columns)
    ).mappings():
        notices[notice["project_id"], notice["reference_key"]].append(notice)
    signed = {
        (project_id, key): first
        for project_id, key, first in conn.execute(
            select(Contract.project_id, Contract.reference_key, func.min(Contract.signing_date))
            .where(Contract.reference_key.is_not(None))
            .group_by(Contract.project_id, Contract.reference_key)
        ).all()
    }
    rows = []
    for key, group in notices.items():
        first = group[0]
        deadline = max((n["deadline"] for n in group if n["deadline"]), default=None)
        status, days = parse.duration_status(first["notice_date"], deadline, signed.get(key))
        rows.append(
            {
                "project_id": key[0],
                "reference_key": key[1],
                "description": first["description"],
                "method": first["method"],
                "procurement_group": first["procurement_group"],
                "first_notice_date": first["notice_date"],
                "deadline": deadline,
                "first_signing_date": signed.get(key),
                "duration_days": days,
                "duration_status": status,
            }
        )
    identity = ("project_id", "reference_key")
    for start in range(0, len(rows), 1000):
        stmt = pg_insert(Tender)
        changed = {c: stmt.excluded[c] for c in rows[0] if c not in identity}
        conn.execute(
            stmt.on_conflict_do_update(index_elements=identity, set_=changed),
            rows[start : start + 1000],
        )
    stale = [
        tender_id
        for tender_id, *key in conn.execute(
            select(Tender.tender_id, Tender.project_id, Tender.reference_key)
        ).all()
        if tuple(key) not in notices
    ]
    conn.execute(delete(Tender).where(Tender.tender_id.in_(stale)))
    conn.execute(
        text(
            """
            UPDATE contract c SET tender_id = m.tender_id
            FROM contract k LEFT JOIN tender m USING (project_id, reference_key)
            WHERE c.contract_number = k.contract_number AND c.supplier_id = k.supplier_id
              AND c.tender_id IS DISTINCT FROM m.tender_id
            """
        )
    )
    return {"rows": len(rows), "status": Counter(r["duration_status"] for r in rows)}


def link_tenders(engine: Engine) -> None:
    with record_run(engine, "tenders") as details, engine.begin() as conn:
        details.update(store_tenders(conn))


STEPS = {
    "projects": load_projects,
    "contracts": load_contracts,
    "notices": load_notices,
    "ratings": load_ratings,
    "governance": load_governance,
    "tenders": link_tenders,
}
