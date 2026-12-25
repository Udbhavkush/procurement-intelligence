"""Load reports. Every step can be rerun safely and only does outstanding work."""

import time
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date
from pathlib import Path

import httpx
from sqlalchemy import Connection, Engine, delete, insert, or_, select, text, update

from ..config import FOCUS_CODES, Settings
from ..db import record_run, upsert
from ..ingest.worldbank import make_client
from ..models import (
    Contract,
    DescriptionEmbedding,
    Document,
    DocumentProject,
    Passage,
    Project,
    Rating,
)
from . import catalog
from .links import link_evidence
from .ratings import read_ratings
from .split import SPLIT_VERSION, split_report

DOWNLOAD_THREADS = 4
EMBED_BATCH = 1024
REPORT_RATINGS = ("ISR", "ICR")


def folder() -> Path:
    path = Settings().data_dir / "raw" / "reports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def focus_projects(conn: Connection) -> list[str]:
    return list(
        conn.scalars(
            select(Contract.project_id)
            .distinct()
            .join(Project, Project.project_id == Contract.project_id)
            .where(Project.country_code.in_(FOCUS_CODES), Project.global_practice.ilike("%health%"))
            .order_by(Contract.project_id)
        )
    )


def store_catalog(conn: Connection, rows: list[dict]) -> int:
    known = set(conn.scalars(select(Project.project_id)))
    links = [
        {"document_id": row["document_id"], "project_id": project_id}
        for row in rows
        for project_id in row["project_ids"]
        if project_id in known
    ]
    linked = {link["document_id"] for link in links}
    documents = [
        {k: v for k, v in row.items() if k != "project_ids"}
        for row in rows
        if row["document_id"] in linked
    ]
    upsert(conn, Document.__table__, documents)
    upsert(conn, DocumentProject.__table__, links)
    return len(documents)


def fetch_file(client: httpx.Client, url: str | None, target: Path) -> bool:
    if target.exists():
        return True
    if not url:
        return False
    for attempt in range(2):
        try:
            response = client.get(url)
        except httpx.TransportError:
            time.sleep(1 + attempt)
            continue
        is_pdf = response.content.startswith(b"%PDF")
        if response.status_code == 200 and is_pdf == (target.suffix == ".pdf"):
            partial = target.with_suffix(".part")
            partial.write_bytes(response.content)
            partial.replace(target)
            return True
        # The server answers 500 for files it does not have, so retrying rarely helps.
        return False
    return False


def load_catalog(engine: Engine) -> None:
    """Find the reports we want and download each one as text, or as a PDF if there is none."""
    with record_run(engine, "reports") as details, make_client() as client:
        with engine.connect() as conn:
            projects = focus_projects(conn)
        rows = catalog.find_reports(client, projects)
        with engine.begin() as conn:
            details["reports"] = store_catalog(conn, rows)
            wanted = conn.execute(
                select(Document.document_id, Document.text_url, Document.pdf_url)
            ).all()

        def fetch(row) -> tuple[str, str]:
            base = folder() / row.document_id
            if fetch_file(client, row.text_url, base.with_suffix(".txt")):
                return row.document_id, "text"
            if fetch_file(client, row.pdf_url, base.with_suffix(".pdf")):
                return row.document_id, "pdf"
            return row.document_id, "unavailable"

        with ThreadPoolExecutor(DOWNLOAD_THREADS) as pool:
            statuses = list(pool.map(fetch, wanted))
        with engine.begin() as conn:
            for document_id, status in statuses:
                conn.execute(
                    update(Document)
                    .where(Document.document_id == document_id)
                    .values(file_status=status)
                )
        details["files"] = Counter(status for _, status in statuses)


def convert_pdfs(engine: Engine) -> None:
    """Convert PDF-only reports to text. Slow the first time: about a second per page."""
    with record_run(engine, "convert") as details:
        with engine.connect() as conn:
            ids = conn.scalars(select(Document.document_id).where(Document.file_status == "pdf"))
            waiting = [i for i in ids if not converted_path(i).exists()]
        details.update(converted=0, failed=[])
        if not waiting:
            return
        from .convert import convert, make_converter

        converter = make_converter()
        for document_id in waiting:
            try:
                convert(converter, folder() / f"{document_id}.pdf", converted_path(document_id))
                details["converted"] += 1
            except Exception as exc:  # one damaged PDF must not stop the rest
                details["failed"].append(f"{document_id}: {exc}"[:200])
        if details["failed"] and not details["converted"]:
            raise RuntimeError("No PDF could be converted")


def converted_path(document_id: str) -> Path:
    return folder() / f"{document_id}.converted.txt"


def read_report(document_id: str, status: str) -> str | None:
    path = folder() / f"{document_id}.txt" if status == "text" else converted_path(document_id)
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else None


def store_report(
    conn: Connection, document_id: str, doc_type: str, published: date, raw: str
) -> int:
    passages = split_report(raw)
    conn.execute(delete(Passage).where(Passage.document_id == document_id))
    if passages:
        conn.execute(
            insert(Passage),
            [
                {"document_id": document_id, "position": position, **asdict(passage)}
                for position, passage in enumerate(passages)
            ],
        )
    ratings = [
        {**asdict(rating), "rated_on": rating.rated_on.isoformat()}
        for rating in read_ratings(doc_type, raw, published)
    ]
    conn.execute(
        update(Document)
        .where(Document.document_id == document_id)
        .values(split_version=SPLIT_VERSION, ratings=ratings)
    )
    return len(passages)


def rebuild_ratings(conn: Connection) -> int:
    """Rebuild report ratings, preferring the report that issued each one over later copies."""
    issued_by = {"ISR": "ISR", "ICR": "ICR"}
    reports = conn.execute(
        select(
            Document.document_id, Document.doc_type, Document.ratings, DocumentProject.project_id
        )
        .join(DocumentProject, DocumentProject.document_id == Document.document_id)
        .where(Document.ratings.is_not(None))
        .order_by(Document.published_on, Document.document_id)
    ).all()
    projects_in = Counter(report.document_id for report in reports)
    best: dict[tuple, tuple[bool, dict]] = {}
    has_own_icr = {
        r.project_id
        for r in reports
        if r.doc_type == "ICR" and any(x["source"] == "ICR" for x in r.ratings)
    }
    for report in reports:
        # A rating in a report on several projects cannot be pinned to one of them.
        if projects_in[report.document_id] > 1:
            continue
        for item in report.ratings:
            original = issued_by[item["source"]] == report.doc_type
            if item["source"] == "ICR" and not original and report.project_id in has_own_icr:
                continue
            row = {
                "project_id": report.project_id,
                "source": item["source"],
                "dimension": item["dimension"],
                "rated_on": date.fromisoformat(item["rated_on"]),
                "value": item["value"],
                "document_id": report.document_id,
            }
            key = tuple(row.values())[:4]
            if key not in best or (original and not best[key][0]):
                best[key] = (original, row)
    conn.execute(delete(Rating).where(Rating.source.in_(REPORT_RATINGS)))
    return upsert(conn, Rating.__table__, [row for _, row in best.values()])


def split_reports(engine: Engine) -> None:
    with record_run(engine, "passages") as details:
        with engine.connect() as conn:
            waiting = conn.execute(
                select(
                    Document.document_id,
                    Document.file_status,
                    Document.doc_type,
                    Document.published_on,
                ).where(
                    Document.file_status.in_(("text", "pdf")),
                    or_(Document.split_version.is_(None), Document.split_version != SPLIT_VERSION),
                )
            ).all()
        details.update(reports=0, passages=0, empty=[])
        for document_id, status, doc_type, published in waiting:
            raw = read_report(document_id, status)
            if raw is None:
                continue
            with engine.begin() as conn:
                count = store_report(conn, document_id, doc_type, published, raw)
            details["reports"] += 1
            details["passages"] += count
            if not count:
                details["empty"].append(document_id)
        with engine.begin() as conn:
            details["ratings"] = rebuild_ratings(conn)


def in_batches(engine: Engine, query) -> Iterator[list]:
    """Repeat a query for outstanding rows until none are left."""
    while True:
        with engine.connect() as conn:
            rows = conn.execute(query.limit(EMBED_BATCH)).all()
        if not rows:
            return
        yield rows


def embed_all(engine: Engine) -> None:
    from ..embeddings import embed

    with record_run(engine, "embeddings") as details:
        details.update(passages=0, descriptions=0)
        passages = (
            select(Passage.passage_id, Document.title, Passage.section, Passage.text)
            .join(Document, Document.document_id == Passage.document_id)
            .where(Passage.embedding.is_(None))
        )
        for rows in in_batches(engine, passages):
            # The title and section say what a passage is about when its text does not.
            vectors = embed([f"{r.title}. {r.section or ''}\n{r.text}" for r in rows])
            with engine.begin() as conn:
                conn.execute(
                    text("UPDATE passage SET embedding = :vector WHERE passage_id = :id"),
                    [
                        {"id": r.passage_id, "vector": str(v.tolist())}
                        for r, v in zip(rows, vectors, strict=True)
                    ],
                )
            details["passages"] += len(rows)
        descriptions = (
            select(Contract.description)
            .distinct()
            .outerjoin(
                DescriptionEmbedding, DescriptionEmbedding.description == Contract.description
            )
            .where(Contract.description.is_not(None), DescriptionEmbedding.description.is_(None))
        )
        for rows in in_batches(engine, descriptions):
            vectors = embed([r.description for r in rows])
            with engine.begin() as conn:
                conn.execute(
                    insert(DescriptionEmbedding),
                    [
                        {"description": r.description, "embedding": v}
                        for r, v in zip(rows, vectors, strict=True)
                    ],
                )
            details["descriptions"] += len(rows)


STEPS = {
    "catalog": load_catalog,
    "convert": convert_pdfs,
    "passages": split_reports,
    "embeddings": embed_all,
    "links": link_evidence,
}
