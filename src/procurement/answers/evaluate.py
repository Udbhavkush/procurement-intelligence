"""Measure answers against questions with known sources, and questions that have no answer."""

import json
import time

import mlflow
from sqlalchemy import Engine

from .. import tracking
from ..config import ROOT
from . import graph as answers
from .search import Filters

QUESTIONS = ROOT / "evaluation" / "questions.json"
EXPERIMENT = "answers"


def has_expected(evidence: list, expected: str) -> bool:
    return any(expected.lower() in " ".join(e.text.split()).lower() for e in evidence)


def evaluate(engine: Engine) -> dict:
    graph = answers.build_graph(engine)
    results = []
    for item in json.loads(QUESTIONS.read_text()):
        started = time.monotonic()
        filters = Filters(country_code=item["country_code"])
        state = answers.run_to_end(graph, item["question"], filters)
        cited = {i for claim in state["claims"] for i in claim.passage_ids}
        expected = item["expected_text"]
        used = [e for e in state["evidence"] if e.passage_id in cited]
        results.append(
            {
                "question": item["question"],
                "answerable": expected is not None,
                "status": state["status"],
                "source_found": expected and has_expected(state["evidence"], expected),
                "source_cited": expected and has_expected(used, expected),
                "claims": [claim.text for claim in state["claims"]],
                "removed": state.get("problems", []),
                "seconds": round(time.monotonic() - started, 1),
            }
        )
        print(f"{results[-1]['seconds']:5.1f}s {state['status']:20} {item['question']}", flush=True)

    answerable = [r for r in results if r["answerable"]]
    others = [r for r in results if not r["answerable"]]
    metrics = {
        "source_found": sum(r["source_found"] for r in answerable) / len(answerable),
        "source_cited": sum(r["source_cited"] for r in answerable) / len(answerable),
        "answered": sum(r["status"] == "ok" for r in answerable) / len(answerable),
        "correctly_declined": sum(r["status"] != "ok" for r in others) / len(others),
        "claims_per_answer": sum(len(r["claims"]) for r in answerable) / len(answerable),
        "median_seconds": sorted(r["seconds"] for r in answerable)[len(answerable) // 2],
    }
    tracking.start(EXPERIMENT)
    with mlflow.start_run():
        mlflow.log_params({"model": answers.MODEL, "questions": len(results)})
        mlflow.log_metrics(metrics)
        mlflow.log_dict(results, "results.json")
    return metrics
