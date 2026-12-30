"""Load procurement plans. Every step can be rerun safely and only does outstanding work."""

import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import asdict
from itertools import batched
from pathlib import Path

import httpx
from sqlalchemy import Engine, delete, insert, or_, select, text, update

from ..config import FOCUS_CODES
from ..db import record_run, upsert
from ..ingest.parse import parse_date
from ..ingest.worldbank import FETCH_THREADS, IncompleteDownload, make_client
from ..models import Contract, Notice, PlanEntry, ProcurementPlan, Project
from ..reports.catalog import fetch_documents
from .entries import count_words, read_entry
from .grid import MergedPlans, Row, read_tables

# The PDF library allows one thread per process, so plans are read in several processes.
READERS = 6
BATCH = 200
_worker: dict = {}


def plan_row(raw: dict, project_id: str) -> dict | None:
    published = parse_date(raw.get("docdt"))
    if not published:
        return None
    return {
        "document_id": raw["id"],
        "project_id": project_id,
        "published_on": published,
        "pdf_url": (raw.get("pdfurl") or "").replace("http://", "https://") or None,
    }


def load_catalog(engine: Engine) -> None:
    """List every published plan revision for projects in the focus countries."""
    with record_run(engine, "plan_catalog") as details, make_client() as client:
        with engine.connect() as conn:
            projects = list(
                conn.scalars(
                    select(Contract.project_id)
                    .distinct()
                    .join(Project, Project.project_id == Contract.project_id)
                    .where(Project.country_code.in_(FOCUS_CODES))
                )
            )

        def fetch(project_id: str) -> list[dict] | None:
            filters = {"projectid": project_id, "docty_exact": "Procurement Plan"}
            try:
                found = fetch_documents(client, filters)
            except (httpx.HTTPError, IncompleteDownload):
                return None
            return [row for raw in found if (row := plan_row(raw, project_id))]

        failed, rows = [], {}
        with ThreadPoolExecutor(FETCH_THREADS) as pool:
            for project_id, found in zip(projects, pool.map(fetch, projects), strict=True):
                if found is None:
                    failed.append(project_id)
                    continue
                # A few plans cover two projects; the first one keeps it.
                for row in found:
                    rows.setdefault(row["document_id"], row)
        with engine.begin() as conn:
            details["plans"] = upsert(conn, ProcurementPlan.__table__, rows.values())
        details.update(projects=len(projects), failed=failed)
        if failed:
            raise IncompleteDownload(f"Plans could not be listed for {len(failed)} projects")


def start_worker(words: Counter) -> None:
    _worker.update(words=words, client=make_client())


def own_rows(rows: list[Row], project_id: str) -> list[Row]:
    """Leave out other projects' plans when a file holds several.

    A plan that names one other project is kept: additional financing has its own project ID, but
    its plan names the parent project.
    """
    if len({row.project_id for row in rows}) < 2:
        return rows
    return [row for row in rows if row.project_id == project_id]


def fetch_entries(
    document_id: str, project_id: str, url: str | None
) -> tuple[str, str, list[dict]]:
    """Download one plan, read its rows and discard the file."""
    content = b""
    for attempt in range(3 if url else 0):
        try:
            content = _worker["client"].get(url).content
            break
        except httpx.TransportError:
            time.sleep(1 + attempt)
    if not content.startswith(b"%PDF"):
        return document_id, "unavailable", []
    with tempfile.NamedTemporaryFile(suffix=".pdf") as file:
        file.write(content)
        file.flush()
        try:
            rows = list(read_tables(Path(file.name)))
        except MergedPlans:
            return document_id, "merged", []
        except Exception:  # one damaged PDF must not stop the rest
            return document_id, "unreadable", []
    entries = {}
    for row in own_rows(rows, project_id):
        if entry := read_entry(row.section, row.cells, _worker["words"]):
            entries[entry.reference_key] = asdict(entry)
    # Before 2017 plans were written by hand, in many layouts that this does not read.
    return document_id, "read" if entries else "no_table", list(entries.values())


def load_entries(engine: Engine) -> None:
    with record_run(engine, "plan_entries") as details:
        with engine.connect() as conn:
            waiting = conn.execute(
                select(
                    ProcurementPlan.document_id, ProcurementPlan.project_id, ProcurementPlan.pdf_url
                )
                .where(
                    or_(ProcurementPlan.status.is_(None), ProcurementPlan.status == "unavailable")
                )
                .order_by(ProcurementPlan.published_on.desc())
            ).all()
            words = count_words(
                [
                    description
                    for column in (Notice.description, Contract.description)
                    for description in conn.scalars(
                        select(column).distinct().where(column.is_not(None))
                    )
                ]
            )
        projects = {row.document_id: row.project_id for row in waiting}
        statuses: Counter = Counter()
        entries = 0
        pool = ProcessPoolExecutor(READERS, initializer=start_worker, initargs=(words,))
        try:
            fields = zip(*waiting, strict=True) if waiting else ([], [], [])
            for results in batched(pool.map(fetch_entries, *fields), BATCH):
                ids = [document_id for document_id, *_ in results]
                with engine.begin() as conn:
                    conn.execute(delete(PlanEntry).where(PlanEntry.document_id.in_(ids)))
                    for document_id, status, found in results:
                        statuses[status] += 1
                        entries += len(found)
                        keys = {
                            "document_id": document_id,
                            "project_id": projects[document_id],
                        }
                        if found:
                            conn.execute(insert(PlanEntry), [{**keys, **row} for row in found])
                        conn.execute(
                            update(ProcurementPlan)
                            .where(ProcurementPlan.document_id == document_id)
                            .values(status=status)
                        )
        finally:
            # Without this, stopping the step would first work through every waiting plan.
            pool.shutdown(cancel_futures=True)
        with engine.begin() as conn:
            conn.execute(text("REFRESH MATERIALIZED VIEW plan_item"))
        details.update(plans=statuses, entries=entries)


STEPS = {"catalog": load_catalog, "entries": load_entries}
