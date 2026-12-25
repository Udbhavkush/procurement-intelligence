"""Clients for the World Bank's public APIs and dataset files."""

import csv
import os
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

SEARCH = "https://search.worldbank.org/api/v2"
INDICATORS = "https://api.worldbank.org/v2"
FILES = "https://financesonefiles.worldbank.org/f-one"

CONTRACT_FILES = {
    "DS04691": (
        "RS03933/Contract_Awards_in_Investment_Project_Financing__since_FY_2017___FY_2019_.csv"
    ),
    "DS00005": "RS00005/Contract_Awards_in_Investment_Project_Financing__Since_FY_2020_.csv",
}
RATINGS_FILE = ("DS00053", "RS00055/IEG_World_Bank_Project_Performance_Ratings.csv")

PROJECT_FIELDS = (
    "id,project_name,countryname,countrycode,regionname,projectstatusdisplay,boardapprovaldate,"
    "closingdate,totalamt,lendinginstr,impagency,envassesmentcategorycode,esrc_ovrl_risk_rate,pdo"
)
# Notices also carry officials' names, emails and phone numbers. Listing the fields we want
# means that personal data is never downloaded.
NOTICE_FIELDS = (
    "id,notice_type,noticedate,submission_deadline_date,project_id,bid_reference_no,"
    "bid_description,procurement_group,procurement_method_name"
)
PAGE = 500
# Without a fixed order, pages overlap and each download silently misses about 1% of rows.
SORTED = {"srt": "id", "order": "asc"}
# Allows for rows added or removed while a download is running.
MIN_COMPLETE = 0.999
ATTEMPTS = 4
FETCH_THREADS = 4


class IncompleteDownload(RuntimeError):
    pass


def make_client() -> httpx.Client:
    return httpx.Client(timeout=60, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})


def get_json(client: httpx.Client, url: str, params: dict) -> dict | list:
    for attempt in range(ATTEMPTS):
        try:
            response = client.get(url, params=params)
            response.raise_for_status()
            return response.json()
        except (httpx.TransportError, httpx.HTTPStatusError, ValueError) as exc:
            permanent = (
                isinstance(exc, httpx.HTTPStatusError)
                and exc.response.status_code < 500
                and exc.response.status_code != 429
            )
            if permanent or attempt == ATTEMPTS - 1:
                raise
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def fetch_projects(client: httpx.Client) -> list[dict]:
    def page(offset: int) -> dict:
        params = {"format": "json", "rows": PAGE, "os": offset, "fl": PROJECT_FIELDS, **SORTED}
        return get_json(client, f"{SEARCH}/projects", params)

    first = page(0)
    total = int(first["total"])
    with ThreadPoolExecutor(FETCH_THREADS) as pool:
        pages = [first, *pool.map(page, range(PAGE, total, PAGE))]
    projects = {p["id"]: p for body in pages for p in body["projects"].values()}
    if len(projects) < int(total * MIN_COMPLETE):
        raise IncompleteDownload(f"Got {len(projects)} of {total} projects")
    return list(projects.values())


def fetch_notices(client: httpx.Client, project_id: str) -> list[dict]:
    notices: dict[str, dict] = {}
    offset, total = 0, 1
    while offset < total:
        params = {
            "format": "json",
            "rows": PAGE,
            "os": offset,
            "fl": NOTICE_FIELDS,
            "project_id": project_id,
            **SORTED,
        }
        page = get_json(client, f"{SEARCH}/procnotices", params)
        total = int(page["total"])
        notices.update({n["id"]: n for n in page["procnotices"]})
        offset += PAGE
    if len(notices) < int(total * MIN_COMPLETE):
        raise IncompleteDownload(f"Got {len(notices)} of {total} notices for {project_id}")
    return [n for n in notices.values() if n.get("project_id") == project_id]


def fetch_indicator(client: httpx.Client, source: int, code: str, years: str) -> list[dict]:
    params = {"format": "json", "per_page": 20000, "source": source, "date": years}
    body = get_json(client, f"{INDICATORS}/country/all/indicator/{code}", params)
    if len(body) < 2 or body[0].get("pages") != 1:
        raise IncompleteDownload(f"Unexpected reply for indicator {code}: {str(body)[:200]}")
    return body[1]


def download(client: httpx.Client, dataset: str, name: str, folder: Path) -> Path:
    """Download a dataset file, skipping it when the server's copy has not changed."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{dataset}.csv"
    tag_file = folder / f"{dataset}.etag"
    headers = {}
    if target.exists() and tag_file.exists():
        headers["If-None-Match"] = tag_file.read_text()
    partial = target.with_suffix(".part")
    with client.stream("GET", f"{FILES}/{dataset}/{name}", headers=headers) as response:
        if response.status_code == httpx.codes.NOT_MODIFIED:
            return target
        response.raise_for_status()
        with partial.open("wb") as out:
            for chunk in response.iter_bytes():
                out.write(chunk)
        expected = response.headers.get("content-length")
        encoded = "content-encoding" in response.headers
        if expected and not encoded and partial.stat().st_size != int(expected):
            raise IncompleteDownload(f"{dataset}: file is shorter than expected")
        tag_file.unlink(missing_ok=True)
        os.replace(partial, target)
        if etag := response.headers.get("etag"):
            tag_file.write_text(etag)
    return target


def read_csv(path: Path) -> Iterator[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        yield from csv.DictReader(handle)
