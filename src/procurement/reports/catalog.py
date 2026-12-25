"""Choose which World Bank reports to load."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date

import httpx

from ..ingest.parse import parse_date, text
from ..ingest.worldbank import FETCH_THREADS, MIN_COMPLETE, PAGE, IncompleteDownload, get_json

DOCUMENTS = "https://search.worldbank.org/api/v3/wds"
FIELDS = "id,docty,docdt,projectid,admreg,count,lang,sectr,display_title,txturl,pdfurl,url"
EVALUATIONS = {
    "Implementation Completion and Results Report": "ICR",
    "Implementation Completion Report Review": "ICRR",
    "Project Performance Assessment Report": "PPAR",
}
PROJECT_REPORTS = {
    **EVALUATIONS,
    "Implementation Status and Results Report": "ISR",
    "Project Appraisal Document": "PAD",
}
REGIONS = ("Eastern and Southern Africa", "Western and Central Africa", "Africa")
# Matches the first year of governance data and keeps lessons close to current rules.
EARLIEST = date(2010, 1, 1)


def fetch_documents(client: httpx.Client, filters: dict) -> list[dict]:
    found: dict[str, dict] = {}
    offset, total = 0, 1
    while offset < total:
        params = {
            "format": "json",
            "rows": PAGE,
            "os": offset,
            "srt": "id",
            "order": "asc",
            "fl": FIELDS,
            **filters,
        }
        page = get_json(client, DOCUMENTS, params)
        total = int(page["total"])
        found.update({d["id"]: d for k, d in page["documents"].items() if k != "facets"})
        offset += PAGE
    if len(found) < int(total * MIN_COMPLETE):
        raise IncompleteDownload(f"Got {len(found)} of {total} documents for {filters}")
    return list(found.values())


def is_health(raw: dict) -> bool:
    return any(
        "health" in (s.get("sector") or "").lower() for s in (raw.get("sectr") or {}).values()
    )


def document_row(raw: dict) -> dict | None:
    doc_type = PROJECT_REPORTS.get(raw.get("docty"))
    published = parse_date(raw.get("docdt"))
    projects = [p.strip() for p in (raw.get("projectid") or "").split(",") if p.strip()]
    # The embedding model and keyword index are English only.
    english = (raw.get("lang") or "English") == "English"
    if not (doc_type and published and projects and english and published >= EARLIEST):
        return None
    return {
        "document_id": raw["id"],
        "doc_type": doc_type,
        "title": text(raw.get("display_title")) or raw["id"],
        "published_on": published,
        "country": text(raw.get("count")),
        "region": text(raw.get("admreg")),
        "url": raw.get("url"),
        "pdf_url": (raw.get("pdfurl") or "").replace("http://", "https://") or None,
        "text_url": (raw.get("txturl") or "").replace("http://", "https://") or None,
        "project_ids": projects,
    }


def find_reports(client: httpx.Client, focus_projects: list[str]) -> list[dict]:
    """Every main report for the focus projects, plus evaluations of African health projects."""
    regional = [
        {"docty_exact": kind, "admreg_exact": region} for kind in EVALUATIONS for region in REGIONS
    ]
    with ThreadPoolExecutor(FETCH_THREADS) as pool:
        by_region = pool.map(lambda f: fetch_documents(client, f), regional)
        by_project = pool.map(lambda p: fetch_documents(client, {"projectid": p}), focus_projects)
        chosen = [d for docs in by_region for d in docs if is_health(d)]
        chosen += [d for docs in by_project for d in docs]
    rows = {d["id"]: document_row(d) for d in chosen}
    return [row for row in rows.values() if row]
