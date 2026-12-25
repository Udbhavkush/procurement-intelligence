import contextlib
from datetime import date
from unittest import mock

import numpy as np
import pandas as pd
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from procurement.predict import features, service, train
from procurement.predict.models import DurationModel
from procurement.predict.train import best_skill, improvement_range, measure, skill

METHODS = {("Request for Bids", "GO"): 100, ("Quality And Cost-Based Selection", "CS"): 300}


def make_tenders(count=400):
    rng = np.random.default_rng(1)
    kinds = [list(METHODS)[i % 2] for i in range(count)]
    notice = pd.date_range("2018-01-01", "2023-12-31", periods=count).normalize()
    days = np.array([METHODS[k] for k in kinds]) * np.exp(rng.normal(0, 0.3, count))
    days = days.round().astype(int)
    return pd.DataFrame(
        {
            "tender_id": range(count),
            "project_id": [f"P{i % 20}" for i in range(count)],
            "description": "Medical equipment",
            "method": [k[0] for k in kinds],
            "procurement_group": [k[1] for k in kinds],
            "notice_date": notice,
            "deadline": notice + pd.Timedelta(days=30),
            "signed_date": notice + pd.to_timedelta(days, unit="D"),
            "duration_days": days,
            "duration_status": "usable",
            "country_code": "KE",
            "region": "Eastern and Southern Africa",
            "lending_instrument": "Investment Project Financing",
            "environmental_category": None,
            "es_risk_rating": "High",
            "commitment_usd": 1e8,
            "approval_date": pd.Timestamp("2017-01-01"),
            "global_practice": "Health",
        }
    )


GOVERNANCE = pd.DataFrame(
    {"GOV": np.arange(10.0)},
    index=pd.MultiIndex.from_product([["KE"], range(2014, 2024)], names=["country_code", "year"]),
)
AS_OF = pd.Timestamp("2025-01-01")


def test_history_never_uses_contracts_signed_after_the_notice():
    tenders = make_tenders(40)
    before = features.add_history(tenders, tenders)
    changed = tenders.copy()
    late = changed["signed_date"] >= tenders["notice_date"].iloc[20]
    changed.loc[late, "duration_days"] = 9999
    after = features.add_history(tenders, changed)
    pd.testing.assert_frame_equal(before.iloc[:21], after.iloc[:21])


def test_governance_scores_come_from_already_published_years():
    built = features.build(make_tenders(4), make_tenders(4), GOVERNANCE)
    assert built["GOV"].iloc[0] == GOVERNANCE.loc[("KE", 2016), "GOV"]


def test_later_facts_are_not_features():
    built = features.build(make_tenders(4), make_tenders(4), GOVERNANCE)
    assert not {"signed_date", "duration_days", "amount_usd", "closing_date"} & set(built)


@pytest.mark.parametrize("kind", ["baseline", "boosted_trees", "survival"])
def test_every_model_learns_the_difference_between_methods(kind):
    tenders = make_tenders()
    last = tenders.tail(2)
    predicted = DurationModel(kind, 365, GOVERNANCE).fit(tenders, AS_OF).predict(last)
    typical = predicted["typical"].to_numpy()
    expected = [
        METHODS[k] for k in last[["method", "procurement_group"]].itertuples(index=False, name=None)
    ]
    assert typical == pytest.approx(expected, rel=0.25)
    assert (predicted["low"] <= predicted["typical"]).all()
    assert (predicted["typical"] <= predicted["high"]).all()


def test_training_leaves_out_recent_notices():
    tenders = make_tenders()
    model = DurationModel("baseline", 365, GOVERNANCE).fit(tenders, pd.Timestamp("2023-01-01"))
    assert sum(model.examples.values()) == (tenders["notice_date"] <= "2022-01-01").sum()


def test_improvement_is_uncertain_when_one_project_drives_it():
    worse = np.ones(100)
    better = np.ones(100)
    better[:10] = 0.0
    spread = pd.Series(np.arange(100) % 10)
    clustered = pd.Series([0] * 10 + [1 + i % 9 for i in range(90)])
    assert improvement_range(better, worse, spread)[0] > 0
    assert improvement_range(better, worse, clustered)[0] == 0


class Packaged:
    def __init__(self):
        tenders = make_tenders()
        self.model = DurationModel("boosted_trees", 365, GOVERNANCE).fit(tenders, AS_OF)
        self.evaluation = {
            "results": {
                "all": {"model": measure(np.array([100.0]), self.model.predict(tenders.head(1)))}
            },
            "median_error_by_group": {"Request for Bids / GO": 12.0},
        }


@pytest.fixture(scope="module")
def packaged():
    return Packaged()


def request(**changes):
    values = {"country_code": "KE", "method": "Request for Bids", "procurement_group": "GO"}
    return service.Tender(**{**values, "notice_date": date(2024, 6, 1), **changes})


def test_service_states_its_assumptions(packaged):
    result = service.predict_tender(request(), "1", packaged, None)
    assert result.status == "ok"
    assert result.low_days <= result.typical_days <= result.high_days
    assert "Bidders get 30 days" in result.assumptions[0]
    assert "No project" in result.assumptions[1]
    assert not {f.name for f in result.factors} & service.PROJECT_FACTORS


def test_service_quotes_the_error_for_the_chosen_method(packaged):
    assert service.predict_tender(request(), "1", packaged, None).typical_error_days == 12


@pytest.mark.parametrize("changes", [{"method": "Direct Selection"}, {"country_code": "FR"}])
def test_service_declines_without_enough_examples(packaged, changes):
    result = service.predict_tender(request(**changes), "1", packaged, None)
    assert result.status == "not_enough_evidence"
    assert result.reason
    assert result.typical_days is None


def test_deadline_before_notice_is_refused():
    with pytest.raises(ValidationError):
        request(deadline=date(2024, 5, 1))


def test_project_must_be_in_the_chosen_country(monkeypatch, packaged):
    monkeypatch.setattr(service.live, "get", lambda: ("1", packaged))
    monkeypatch.setattr(service, "load_project", lambda _: {"country_code": "UG"})
    with pytest.raises(HTTPException) as error:
        service.predict(request(project_id="P1"))
    assert error.value.status_code == 422


def evaluation(model_loss, **extra):
    losses = {"model": {"quantile_loss": model_loss}, "baseline": {"quantile_loss": 100.0}}
    return {"results": {"all": losses}, **extra}


def test_new_models_are_compared_with_the_best_so_far():
    assert best_skill(None) is None
    assert best_skill(evaluation(80.0)) == pytest.approx(0.2)
    # A model let through slightly below the best does not lower the bar for the next one.
    assert best_skill(evaluation(81.0, best_skill=0.2)) == 0.2


@pytest.fixture
def published(monkeypatch):
    """Run train() on made-up tenders, with MLflow and the database replaced."""
    calls = []
    quiet = mock.MagicMock()
    quiet.start_run.return_value.__exit__.return_value = False
    monkeypatch.setattr(train, "mlflow", quiet)
    monkeypatch.setattr(train, "start_tracking", lambda: None)
    monkeypatch.setattr(train, "CANDIDATES", [("baseline", 365), ("boosted_trees", 365)])
    monkeypatch.setattr(train, "record_run", lambda *_: contextlib.nullcontext({}))
    monkeypatch.setattr(features, "load_tenders", lambda _: make_tenders())
    monkeypatch.setattr(features, "load_governance", lambda _: GOVERNANCE)
    monkeypatch.setattr(train, "improvement_range", lambda *_: (0.1, 0.2))
    monkeypatch.setattr(train, "COVERAGE_LIMITS", (0, 1))
    monkeypatch.setattr(
        train, "publish", lambda _, summary, live: calls.append((summary, live)) or 7
    )
    return calls


def test_first_model_is_published(monkeypatch, published):
    monkeypatch.setattr(train, "live_evaluation", lambda: None)
    train.train(mock.MagicMock(), date(2025, 6, 1))
    [(summary, live)] = published
    assert live
    assert summary["best_skill"] == skill(summary)


def test_clearly_worse_model_waits_for_approval(monkeypatch, published):
    monkeypatch.setattr(train, "live_evaluation", lambda: evaluation(100.0, best_skill=0.99))
    with pytest.raises(train.ModelRejected, match="Version 7"):
        train.train(mock.MagicMock(), date(2025, 6, 1))
    [(summary, live)] = published
    assert not live
    assert summary["best_skill"] == skill(summary)
