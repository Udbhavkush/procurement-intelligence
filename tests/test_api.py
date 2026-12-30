import contextlib
import json
from datetime import date

import anyio
import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert
from starlette.requests import ClientDisconnect

from procurement import api
from procurement.models import (
    Contract,
    Document,
    DocumentProject,
    Feedback,
    Passage,
    Project,
    Rating,
    Supplier,
)

PLAN = {
    "country_code": "KE",
    "method": "Request for Bids",
    "procurement_group": "GO",
    "description": "ultrasound machines",
}


@pytest.fixture(scope="module")
def client(engine):
    with engine.begin() as conn:
        conn.execute(
            insert(Project).values(
                project_id="P1", name="Kenya Health", country_code="KE", global_practice="Health"
            )
        )
        conn.execute(insert(Supplier).values(supplier_id="S1", name="Supplier"))
        conn.execute(
            insert(Contract).values(
                contract_number="1",
                supplier_id="S1",
                project_id="P1",
                source="DS",
                description="Beds",
                country="Kenya",
                category="Goods",
                method="Request for Bids",
                signing_date=date(2020, 1, 1),
                fiscal_year=2020,
                amount_usd=10,
            )
        )
        conn.execute(
            insert(Document).values(
                document_id="D1", doc_type="ICR", title="Report", published_on=date(2021, 1, 1)
            )
        )
        conn.execute(insert(DocumentProject).values(document_id="D1", project_id="P1"))
        for position in range(3):
            conn.execute(
                insert(Passage).values(
                    document_id="D1",
                    position=position,
                    topic="lesson",
                    page_start=1,
                    page_end=1,
                    text=f"text {position}",
                )
            )
        for source, value in (("ISR", "Satisfactory"), ("ICRR", "Unsatisfactory")):
            dimension = "objective_progress" if source == "ISR" else "outcome"
            conn.execute(
                insert(Rating).values(
                    project_id="P1",
                    source=source,
                    dimension=dimension,
                    rated_on=date(2021, 1, 1),
                    value=value,
                )
            )
    api.app.dependency_overrides[api.get_engine] = lambda: engine
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()
    with engine.begin() as conn:
        for table in (
            Feedback,
            Rating,
            Passage,
            DocumentProject,
            Document,
            Contract,
            Supplier,
            Project,
        ):
            conn.execute(delete(table))


def test_project_page_shows_conflicting_ratings(client):
    body = client.get("/api/projects/P1").json()
    assert body["conflict"]["serious"]
    assert body["conflict"]["most_trusted"]["source"] == "ICRR"
    assert body["contract_totals"] == {"contracts": 1, "amount_usd": 10.0}
    assert client.get("/api/projects/NOPE").status_code == 404


def test_project_search_treats_wildcards_as_text(client):
    assert len(client.get("/api/projects", params={"search": "kenya"}).json()) == 1
    assert client.get("/api/projects", params={"search": "%"}).json() == []


def test_project_search_matches_words_in_any_order(client):
    assert len(client.get("/api/projects", params={"search": "health  KENYA p1"}).json()) == 1
    assert client.get("/api/projects", params={"search": "kenya roads"}).json() == []


def test_passage_comes_with_its_neighbours(client, engine):
    with engine.connect() as conn:
        middle = conn.scalar(Passage.__table__.select().where(Passage.position == 1))
    body = client.get(f"/api/passages/{middle}").json()
    assert (body["before"], body["text"], body["after"]) == (["text 0"], "text 1", ["text 2"])


def test_plan_still_works_without_the_prediction_service(client, monkeypatch):
    def refuse(*_, **__):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(api.httpx, "post", refuse)
    monkeypatch.setattr(api, "find_similar", lambda *_: [])
    body = client.post("/api/plans", json=PLAN).json()
    assert body["prediction"]["status"] == "unavailable"
    assert "ultrasound machines (goods, Request for Bids) in Kenya" in body["question"]


def test_plan_passes_on_the_reason_a_request_was_refused(client, monkeypatch):
    reply = httpx.Response(422, json={"detail": "P9 is not in KE"})
    monkeypatch.setattr(api.httpx, "post", lambda *_, **__: reply)
    response = client.post("/api/plans", json=PLAN)
    assert (response.status_code, response.json()["detail"]) == (422, "P9 is not in KE")


class Graph:
    def __init__(self, *updates, error=None):
        self.updates = updates
        self.error = error

    def stream(self, *_, **__):
        yield from self.updates
        if self.error:
            raise self.error


def ask(client, graph):
    api.app.dependency_overrides[api.get_graph] = lambda: graph
    response = client.post("/api/answers", json={"question": "What went wrong?"})
    return [json.loads(line) for line in response.text.splitlines()]


def test_answer_streams_steps_then_the_result(client):
    events = ask(
        client,
        Graph(
            {"search": {"evidence": []}},
            {"decline": {"status": "not_enough_evidence", "claims": []}},
        ),
    )
    assert [e.get("step") for e in events[:2]] == ["search", "decline"]
    assert events[2]["answer"]["status"] == "not_enough_evidence"


def test_failure_while_answering_is_reported_and_does_not_block_the_next(client):
    events = ask(client, Graph(error=RuntimeError("no model")))
    assert events[-1]["type"] == "error"
    assert "no model" not in events[-1]["message"]
    assert not api.WRITING.locked()


@pytest.mark.parametrize("version", ["2.3", "2.4"])
def test_leaving_mid_answer_lets_the_next_question_through(monkeypatch, version):
    """Servers report a lost connection in one of two ways, depending on the ASGI version."""

    def two_steps(*_):
        yield "search", {}
        yield "write", {}

    monkeypatch.setattr(api, "run", two_steps)
    response = api.answer(api.Question(question="What went wrong?"), engine=None, graph=None)
    sent = []

    async def visit() -> None:
        left = anyio.Event()

        async def receive() -> dict:
            await left.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict) -> None:
            if message.get("body"):
                sent.append(message)
                left.set()
                if version == "2.4":
                    raise OSError("connection lost")
                await anyio.sleep(1)

        scope = {"type": "http", "asgi": {"spec_version": version}}
        with contextlib.suppress(ClientDisconnect):
            await response(scope, receive, send)
        # Checked before the event loop ends, because ending it would release the lock anyway.
        assert not api.WRITING.locked()

    anyio.run(visit)
    assert len(sent) == 1


def test_only_approved_feedback_is_shown_and_only_once_reviewed(client, engine, monkeypatch):
    same = [np.eye(384)[0]]
    monkeypatch.setattr(api.feedback, "embed", lambda texts: same)
    opinion = {
        "question": "What went wrong?",
        "helpful": False,
        "reason": "missing",
        "comment": "Ask jane@moh.go.ke about customs",
        "claims": [],
    }
    declined = Graph({"decline": {"status": "not_enough_evidence", "claims": [], "evidence": []}})
    created = client.post("/api/feedback", json=opinion)
    number = created.json()["feedback_id"]
    client.post("/api/feedback", json={**opinion, "helpful": True, "comment": None})

    [item] = client.get("/api/feedback").json()["waiting"]
    assert "jane" not in item["comment"]
    assert ask(client, declined)[-1]["answer"]["notes"] == []

    review = f"/api/feedback/{number}/review"
    assert client.post(review, json={"note": "Customs caused delays too."}).status_code == 200
    assert client.post(review, json={"note": "Again"}).status_code == 404
    [note] = ask(client, declined)[-1]["answer"]["notes"]
    assert note["note"] == "Customs caused delays too."
    assert client.get("/api/feedback").json()["waiting"] == []


def test_dismissed_feedback_is_never_shown(client):
    opinion = {"question": "Too vague?", "helpful": False, "claims": []}
    number = client.post("/api/feedback", json=opinion).json()["feedback_id"]
    assert client.post(f"/api/feedback/{number}/review", json={}).status_code == 200
    assert client.get("/api/feedback").json()["waiting"] == []
