"""Main API for the web interface.

It must never import LightGBM, which crashes beside PyTorch, so predictions come over HTTP from
the prediction service.
"""

import json
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import date
from functools import lru_cache
from threading import Lock
from typing import Annotated, Literal

import anyio
import httpx
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import Engine, text
from starlette.types import Receive, Scope, Send

from .answers import feedback
from .answers.conflicts import find_conflicts
from .answers.contracts import CATEGORIES, find_similar
from .answers.graph import State, build_graph, run
from .answers.search import Filters
from .config import FOCUS_CODES, FOCUS_COUNTRIES, Settings
from .db import make_engine
from .embeddings import embed_query
from .plans.check import check_tender
from .plans.warnings import find_warnings

log = logging.getLogger("uvicorn.error")
COUNTRIES = dict(zip(FOCUS_CODES, FOCUS_COUNTRIES, strict=True))
# The language model fills most of the laptop's memory, so answers are written one at a time.
WRITING = Lock()


@asynccontextmanager
async def load_model(_: FastAPI) -> AsyncIterator[None]:
    """Load the search model before taking requests, so the first user doesn't wait for it."""
    await run_in_threadpool(embed_query, "warm up")
    yield


app = FastAPI(title="Procurement Intelligence", lifespan=load_model)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return make_engine()


@lru_cache(maxsize=1)
def get_graph():
    return build_graph(get_engine())


Database = Annotated[Engine, Depends(get_engine)]
Answerer = Annotated[object, Depends(get_graph)]


class Plan(BaseModel):
    country_code: Literal["ET", "KE", "RW", "TZ", "UG"]
    method: str = Field(max_length=100)
    procurement_group: Literal["GO", "CW", "CS", "NC"]
    description: str = Field(min_length=3, max_length=500)
    project_id: str | None = None
    notice_date: date | None = None
    deadline: date | None = None
    estimated_usd: float | None = Field(default=None, gt=0, le=1e10)

    def window_days(self) -> int | None:
        return (
            (self.deadline - self.notice_date).days if self.deadline and self.notice_date else None
        )

    def question(self) -> str:
        return (
            f"What problems, delays and lessons matter when procuring {self.description.strip()} "
            f"({CATEGORIES[self.procurement_group].lower()}, {self.method}) "
            f"in {COUNTRIES[self.country_code]}?"
        )


class Question(BaseModel):
    question: str = Field(min_length=5, max_length=500)
    country_code: Literal["ET", "KE", "RW", "TZ", "UG"] | None = None
    project_id: str | None = None


class Opinion(BaseModel):
    """A user's view of one answer, with the claims they were shown."""

    question: str = Field(min_length=5, max_length=1000)
    country_code: Literal["ET", "KE", "RW", "TZ", "UG"] | None = None
    project_id: str | None = None
    helpful: bool
    reason: Literal["wrong", "off_topic", "missing", "unclear"] | None = None
    comment: str | None = Field(default=None, max_length=1000)
    claims: list[dict] = Field(max_length=20)


class Review(BaseModel):
    """An approved note, or nothing to dismiss the feedback."""

    note: str | None = Field(default=None, max_length=500)


def rows(engine: Engine, query: str, **values) -> list[dict]:
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(text(query), values).mappings()]


@app.get("/api/options")
def options(engine: Database) -> dict:
    """Choices for the planning form."""
    methods = rows(
        engine,
        """
        SELECT method, procurement_group, count(*) AS tenders FROM tender
        WHERE method IS NOT NULL AND procurement_group IS NOT NULL
        GROUP BY method, procurement_group HAVING count(*) >= 5 ORDER BY tenders DESC
        """,
    )
    projects = rows(
        engine,
        """
        SELECT project_id, name, country_code FROM project
        WHERE country_code = ANY(:focus) AND global_practice ILIKE '%health%'
        ORDER BY country_code, name
        """,
        focus=list(FOCUS_CODES),
    )
    return {
        "countries": [{"code": code, "name": name} for code, name in COUNTRIES.items()],
        "categories": [{"code": code, "name": name} for code, name in CATEGORIES.items()],
        "methods": methods,
        "projects": projects,
    }


def fetch_prediction(plan: Plan) -> dict:
    """Ask the prediction service. The rest of the page still works when it is down."""
    body = plan.model_dump(mode="json", exclude_none=True)
    try:
        response = httpx.post(f"{Settings().prediction_url}/predict", json=body, timeout=15)
    except httpx.TransportError:
        return {"status": "unavailable", "reason": "The prediction service is not running."}
    if response.status_code == 422:
        raise HTTPException(422, response.json()["detail"])
    if response.is_error:
        log.error("Prediction service answered %s: %s", response.status_code, response.text[:300])
        return {"status": "unavailable", "reason": "The prediction service had a problem."}
    return response.json()


@app.post("/api/plans")
def plan_tender(plan: Plan, engine: Database) -> dict:
    prediction = fetch_prediction(plan)
    with engine.connect() as conn:
        similar = find_similar(conn, plan.description, plan.procurement_group, plan.country_code)
        checks = check_tender(
            conn, plan.method, plan.procurement_group, plan.window_days(), plan.estimated_usd
        )
    return {
        "question": plan.question(),
        "prediction": prediction,
        "checks": [asdict(check) for check in checks],
        "similar_contracts": [asdict(contract) for contract in similar],
    }


def describe_answer(engine: Engine, state: State, request: Question) -> dict:
    """Send only cited passages: the rest were read but support nothing on screen."""
    cited = {i for claim in state["claims"] for i in claim.passage_ids}
    sources = [e for e in state["evidence"] if e.passage_id in cited]
    projects = sorted({p for source in sources for p in source.project_ids})
    with engine.connect() as conn:
        conflicts = find_conflicts(conn, projects)
        notes = feedback.notes_for(conn, request.question, request.country_code)
    return {
        "status": state["status"],
        "claims": [asdict(claim) for claim in state["claims"]],
        "sources": [asdict(source) for source in sources],
        "conflicts": [asdict(conflict) for conflict in conflicts],
        "notes": [asdict(note) for note in notes],
        "removed_claims": state.get("removed", 0),
        "searched_for": state.get("search_question"),
    }


def answer_events(engine: Engine, graph, request: Question) -> Iterator[str]:
    """One JSON object per line: each step as it finishes, then the answer or an error."""

    def line(kind: str, **values) -> str:
        return json.dumps(jsonable_encoder({"type": kind, **values})) + "\n"

    filters = Filters(country_code=request.country_code, project_id=request.project_id)
    # Pausing between attempts lets a user who gives up leave the queue.
    while not WRITING.acquire(timeout=1):
        yield line("step", step="waiting")
    try:
        try:
            final: State = {}
            for step, state in run(graph, request.question, filters):
                final = state
                yield line("step", step=step)
            yield line("answer", answer=describe_answer(engine, final, request))
        except Exception:
            # The response has already started, so its status code can no longer change.
            log.exception("Could not answer")
            yield line("error", message="The answer could not be written. Is Ollama running?")
    finally:
        WRITING.release()


class AnswerStream(StreamingResponse):
    """Stop the work when the user leaves.

    Otherwise an abandoned answer stays paused half-way, still holding the lock, and every later
    question waits for it.
    """

    def __init__(self, events: Iterator[str]) -> None:
        super().__init__(
            events,
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )
        self.events = events

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await run_in_threadpool(self.events.close)


@app.post("/api/answers")
def answer(request: Question, engine: Database, graph: Answerer) -> StreamingResponse:
    return AnswerStream(answer_events(engine, graph, request))


@app.post("/api/feedback", status_code=201)
def give_feedback(opinion: Opinion, engine: Database) -> dict:
    with engine.begin() as conn:
        return {"feedback_id": feedback.save(conn, opinion.model_dump())}


@app.get("/api/feedback")
def feedback_to_review(engine: Database) -> dict:
    with engine.connect() as conn:
        waiting = feedback.waiting(conn)
    totals = rows(
        engine,
        """
        SELECT count(*) AS answers, count(*) FILTER (WHERE helpful) AS helpful,
               count(*) FILTER (WHERE status = 'approved') AS approved FROM feedback
        """,
    )
    return {"waiting": waiting, "totals": totals[0]}


@app.post("/api/feedback/{feedback_id}/review")
def review_feedback(feedback_id: int, decision: Review, engine: Database) -> dict:
    with engine.begin() as conn:
        if not feedback.review(conn, feedback_id, decision.note):
            raise HTTPException(404, "This feedback was already reviewed")
    return {"feedback_id": feedback_id}


@app.get("/api/passages/{passage_id}")
def passage(passage_id: int, engine: Database) -> dict:
    """A passage with the text around it, so a reader can judge it in context."""
    found = rows(
        engine,
        """
        SELECT s.passage_id, s.position, s.section, s.page_start, s.page_end, s.text,
               d.document_id, d.title, d.doc_type, d.country, d.published_on, d.pdf_url, d.url
        FROM passage s JOIN document d USING (document_id) WHERE s.passage_id = :id
        """,
        id=passage_id,
    )
    if not found:
        raise HTTPException(404, "This passage no longer exists")
    [item] = found
    around = rows(
        engine,
        """
        SELECT position, text FROM passage
        WHERE document_id = :document AND position BETWEEN :position - 2 AND :position + 2
          AND position <> :position
        ORDER BY position
        """,
        document=item["document_id"],
        position=item["position"],
    )
    item["before"] = [r["text"] for r in around if r["position"] < item["position"]][-1:]
    item["after"] = [r["text"] for r in around if r["position"] > item["position"]][:1]
    return item


@app.get("/api/projects")
def projects(engine: Database, search: Annotated[str, Query(max_length=100)] = "") -> list[dict]:
    """Health projects in the focus countries, with what we hold on each."""
    return rows(
        engine,
        """
        SELECT p.project_id, p.name, p.country_code, p.status, p.approval_date,
               p.commitment_usd::float AS commitment_usd,
               (SELECT count(DISTINCT contract_number) FROM contract c
                WHERE c.project_id = p.project_id) AS contracts,
               (SELECT count(*) FROM document_project d JOIN document USING (document_id)
                WHERE d.project_id = p.project_id AND file_status <> 'unavailable') AS reports
        FROM project p
        WHERE p.country_code = ANY(:focus) AND p.global_practice ILIKE '%health%'
          -- Every word must appear somewhere, so "kenya health" works. strpos has no wildcards.
          AND NOT EXISTS (
              SELECT FROM unnest(CAST(:words AS text[])) AS word
              WHERE strpos(lower(concat_ws(' ', p.name, p.project_id, p.country)), word) = 0
          )
        ORDER BY contracts DESC
        """,
        focus=list(FOCUS_CODES),
        words=search.lower().split(),
    )


@app.get("/api/projects/{project_id}")
def project(project_id: str, engine: Database) -> dict:
    found = rows(
        engine,
        """
        SELECT project_id, name, country, country_code, region, status, approval_date,
               commitment_usd::float AS commitment_usd, lending_instrument, implementing_agency,
               es_risk_rating, objective, global_practice
        FROM project WHERE project_id = :id
        """,
        id=project_id,
    )
    if not found:
        raise HTTPException(404, "Unknown project")
    with engine.connect() as conn:
        conflicts = find_conflicts(conn, [project_id])
        monitoring = find_warnings(conn, project_id)
    return {
        **found[0],
        "conflict": asdict(conflicts[0]) if conflicts else None,
        "monitoring": {**monitoring, "warnings": [asdict(w) for w in monitoring["warnings"]]},
        "ratings": rows(
            engine,
            """
            SELECT source, dimension, rated_on, value, document_id FROM rating
            WHERE project_id = :id ORDER BY rated_on, source, dimension
            """,
            id=project_id,
        ),
        "contracts": rows(
            engine,
            """
            SELECT c.contract_number, max(c.description) AS description,
                   max(c.category) AS category, max(c.method) AS method,
                   max(c.signing_date) AS signing_date,
                   sum(c.amount_usd)::float AS amount_usd,
                   array_agg(DISTINCT s.name) AS suppliers,
                   max(t.duration_days) FILTER (WHERE t.duration_status = 'usable') AS duration_days
            FROM contract c JOIN supplier s USING (supplier_id)
            LEFT JOIN tender t ON t.tender_id = c.tender_id
            WHERE c.project_id = :id GROUP BY c.contract_number
            ORDER BY amount_usd DESC LIMIT 50
            """,
            id=project_id,
        ),
        "contract_totals": rows(
            engine,
            """
            SELECT count(DISTINCT contract_number) AS contracts,
                   sum(amount_usd)::float AS amount_usd
            FROM contract WHERE project_id = :id
            """,
            id=project_id,
        )[0],
        "evidence": rows(
            engine,
            """
            SELECT * FROM (
                -- Successive progress reports open with the same words: show only the best one.
                SELECT DISTINCT ON (left(s.text, 80)) l.passage_id, l.method, l.confidence,
                       l.relevance,
                       c.description AS contract, s.text, s.page_start, d.title, d.doc_type,
                       count(*) OVER (PARTITION BY l.passage_id) AS contracts
                FROM evidence_link l
                JOIN contract c USING (contract_number, supplier_id)
                JOIN passage s USING (passage_id)
                JOIN document d USING (document_id)
                WHERE c.project_id = :id ORDER BY left(s.text, 80), l.confidence DESC
            ) best ORDER BY confidence DESC LIMIT 10
            """,
            id=project_id,
        ),
        "reports": rows(
            engine,
            """
            SELECT document_id, doc_type, title, published_on, pdf_url, file_status
            FROM document JOIN document_project USING (document_id)
            WHERE project_id = :id ORDER BY published_on DESC
            """,
            id=project_id,
        ),
    }


@app.get("/api/status")
def status(engine: Database) -> dict:
    """How fresh and complete the data is, and how well the model did in its test."""
    try:
        reply = httpx.get(f"{Settings().prediction_url}/health", timeout=5)
        model = reply.json() if reply.is_success else None
    except httpx.TransportError:
        model = None
    return {
        "counts": rows(
            engine,
            """
            SELECT (SELECT count(*) FROM project) AS projects,
                   (SELECT count(DISTINCT contract_number) FROM contract) AS contracts,
                   (SELECT count(*) FROM notice) AS notices,
                   (SELECT count(*) FROM tender) AS tenders,
                   (SELECT count(*) FROM passage) AS passages,
                   (SELECT count(*) FROM procurement_plan WHERE status = 'read') AS plans,
                   (SELECT count(*) FROM plan_item) AS planned_purchases,
                   (SELECT count(*) FROM document WHERE file_status <> 'unavailable') AS reports,
                   (SELECT count(*) FROM document WHERE file_status = 'unavailable')
                       AS missing_reports
            """,
        )[0],
        "tender_matching": rows(
            engine,
            """
            SELECT duration_status AS status, count(*) AS tenders FROM tender
            GROUP BY duration_status ORDER BY tenders DESC
            """,
        ),
        "steps": rows(
            engine,
            """
            SELECT DISTINCT ON (step) step, status, started_at, finished_at,
                   details->>'error' AS error
            FROM ingest_run ORDER BY step, run_id DESC
            """,
        ),
        "model": model,
    }
