"""Choose, test and publish the tender duration model. Every run is recorded in MLflow.

Settings are chosen on two earlier years. The chosen model then faces one later year it has
never seen. It is published only if it clearly beats the baseline there and is not clearly worse
than the live model.
"""

import sys
from datetime import date

import mlflow
import numpy as np
import pandas as pd
from sqlalchemy import Engine

from ..config import FOCUS_CODES
from ..db import record_run
from . import features
from .models import QUANTILES, TARGET_COVERAGE, DurationModel
from .registry import LIVE, live_evaluation, publish, start_tracking

CANDIDATES = [
    ("baseline", 365),
    ("baseline", 548),
    ("boosted_trees", 365),
    ("boosted_trees", 548),
    ("survival", 365),
    ("survival", 548),
]
# 98% of matched tenders are signed within two years, so a test year is complete by then.
FOLLOW_UP = pd.DateOffset(years=2)
YEAR = pd.DateOffset(years=1)
# What the service does not know when a user plans a tender without naming a project.
PROJECT_FACTS = [
    "project_id",
    "lending_instrument",
    "environmental_category",
    "es_risk_rating",
    "commitment_usd",
    "approval_date",
]
MIN_TESTED = 20
# How far skill may fall below the best so far. Reordering the data alone moved it by 0.004.
SKILL_TOLERANCE = 0.02
COVERAGE_LIMITS = (TARGET_COVERAGE - 0.1, TARGET_COVERAGE + 0.1)


class ModelRejected(RuntimeError):
    pass


def quantile_loss(actual: np.ndarray, predicted: pd.DataFrame) -> np.ndarray:
    """Average quantile (pinball) loss per tender. Lower is better; it rewards tight ranges."""
    losses = []
    for quantile, column in zip(QUANTILES, ("low", "typical", "high"), strict=True):
        gap = actual - predicted[column].to_numpy()
        losses.append(np.maximum(quantile * gap, (quantile - 1) * gap))
    return np.mean(losses, axis=0)


def measure(actual: np.ndarray, predicted: pd.DataFrame) -> dict:
    error = np.abs(actual - predicted["typical"].to_numpy())
    inside = (actual >= predicted["low"]) & (actual <= predicted["high"])
    return {
        "quantile_loss": float(quantile_loss(actual, predicted).mean()),
        "mean_error_days": float(error.mean()),
        "median_error_days": float(np.median(error)),
        "coverage": float(inside.mean()),
        "range_width_days": float((predicted["high"] - predicted["low"]).mean()),
    }


def backtest(
    tenders: pd.DataFrame,
    governance: pd.DataFrame,
    kind: str,
    maturity: int,
    start: pd.Timestamp,
    hide_project: bool = False,
) -> tuple[pd.DataFrame, np.ndarray, pd.DataFrame]:
    """Train on what was known at a date, then predict the notices of the following year."""
    model = DurationModel(kind, maturity, governance).fit(tenders, start)
    usable = tenders["duration_status"].eq("usable")
    in_year = (tenders["notice_date"] >= start) & (tenders["notice_date"] < start + YEAR)
    test = tenders[usable & in_year]
    # History moves on during the year, but each tender still sees only earlier contracts.
    past = features.finished(tenders, start + YEAR)
    known = test.assign(**dict.fromkeys(PROJECT_FACTS)) if hide_project else test
    known = known.astype({"commitment_usd": float, "approval_date": "datetime64[ns]"})
    return test, test["duration_days"].to_numpy(dtype=float), model.predict(known, past)


def improvement_range(
    better: np.ndarray, worse: np.ndarray, projects: pd.Series, rounds: int = 2000
) -> tuple[float, float]:
    """95% range for the relative improvement, resampling whole projects.

    Tenders in one project resemble each other, so treating them as independent would make the
    result look more certain than it is.
    """
    totals = pd.DataFrame({"better": better, "worse": worse}).groupby(projects.to_numpy()).sum()
    picks = np.random.default_rng(0).integers(0, len(totals), (rounds, len(totals)))
    sums = totals.to_numpy()[picks].sum(axis=1)
    low, high = np.quantile(1 - sums[:, 0] / sums[:, 1], [0.025, 0.975])
    return float(low), float(high)


def skill(evaluation: dict) -> float:
    """Share of the baseline's loss that the model removes.

    Each year's test uses different tenders. Measuring against the baseline on the same tenders
    keeps a hard year from looking like a worse model.
    """
    result = evaluation["results"]["all"]
    return 1 - result["model"]["quantile_loss"] / result["baseline"]["quantile_loss"]


def best_skill(evaluation: dict | None) -> float | None:
    """The skill to compare with. It never falls by itself, so small declines cannot add up."""
    return evaluation and evaluation.get("best_skill", skill(evaluation))


def choose(tenders: pd.DataFrame, governance: pd.DataFrame, test_start: pd.Timestamp) -> dict:
    best: dict[str, tuple[float, int]] = {}
    for kind, maturity in CANDIDATES:
        with mlflow.start_run(run_name=f"{kind}-{maturity}", nested=True):
            mlflow.log_params({"kind": kind, "maturity_days": maturity})
            losses = []
            for years_back in (2, 1):
                start = test_start - pd.DateOffset(years=years_back)
                _, actual, predicted = backtest(tenders, governance, kind, maturity, start)
                result = measure(actual, predicted)
                losses.append(result["quantile_loss"])
                mlflow.log_metrics({f"validation_{start.year}_{k}": v for k, v in result.items()})
            loss = float(np.mean(losses))
            mlflow.log_metric("validation_quantile_loss", loss)
            if kind not in best or loss < best[kind][0]:
                best[kind] = (loss, maturity)
    return best


def slices(test: pd.DataFrame, known_projects: set) -> dict[str, np.ndarray]:
    health = test["global_practice"].fillna("").str.contains("Health")
    return {
        "all": np.ones(len(test), dtype=bool),
        "new_projects": ~test["project_id"].isin(known_projects).to_numpy(),
        "focus_countries": test["country_code"].isin(FOCUS_CODES).to_numpy(),
        "focus_health": (test["country_code"].isin(FOCUS_CODES) & health).to_numpy(),
    }


def errors_by_group(test: pd.DataFrame, actual: np.ndarray, predicted: pd.DataFrame) -> dict:
    """Typical error for each method and category that was tested often enough to say."""
    errors = pd.Series(np.abs(actual - predicted["typical"].to_numpy()))
    names = (test["method"] + " / " + test["procurement_group"]).to_numpy()
    groups = errors.groupby(names)
    return groups.median()[groups.size() >= MIN_TESTED].to_dict()


def train(engine: Engine, as_of: date | None = None) -> None:
    if "torch" in sys.modules:
        raise RuntimeError("LightGBM and PyTorch crash when loaded together; use a new process")
    now = pd.Timestamp(as_of or date.today())
    test_start = now - FOLLOW_UP - YEAR
    start_tracking()
    with record_run(engine, "train") as details, mlflow.start_run(run_name=f"train-{now.date()}"):
        with engine.connect() as conn:
            tenders = features.load_tenders(conn)
            governance = features.load_governance(conn)
        best = choose(tenders, governance, test_start)
        kind = min((k for k in best if k != "baseline"), key=lambda k: best[k][0])
        maturity = best[kind][1]
        mlflow.log_params({"kind": kind, "maturity_days": maturity, "as_of": str(now.date())})

        test, actual, predicted = backtest(tenders, governance, kind, maturity, test_start)
        _, _, simple = backtest(tenders, governance, "baseline", best["baseline"][1], test_start)
        known = set(features.finished(tenders, test_start)["project_id"])
        report = {}
        for name, mask in slices(test, known).items():
            if mask.any():
                report[name] = {
                    "tenders": int(mask.sum()),
                    "model": measure(actual[mask], predicted[mask]),
                    "baseline": measure(actual[mask], simple[mask]),
                }
                for who in ("model", "baseline"):
                    metrics = {f"test_{name}_{who}_{k}": v for k, v in report[name][who].items()}
                    mlflow.log_metrics(metrics)
        *_, unnamed = backtest(tenders, governance, kind, maturity, test_start, hide_project=True)
        without_project = measure(actual, unnamed)
        mlflow.log_metrics({f"test_without_project_{k}": v for k, v in without_project.items()})
        low, high = improvement_range(
            quantile_loss(actual, predicted), quantile_loss(actual, simple), test["project_id"]
        )
        mlflow.log_metrics({"improvement_low": low, "improvement_high": high})
        summary = {
            "kind": kind,
            "maturity_days": maturity,
            "test_period": [str(test_start.date()), str((test_start + YEAR).date())],
            "improvement_range": [low, high],
            "results": report,
            "without_project": without_project,
            "median_error_by_group": errors_by_group(test, actual, predicted),
        }
        new, best_so_far = skill(summary), best_skill(live_evaluation())
        worse = best_so_far is not None and new < best_so_far - SKILL_TOLERANCE
        # If a person approves a worse model, later ones are compared with that one.
        summary["best_skill"] = new if worse or best_so_far is None else max(new, best_so_far)
        mlflow.log_metric("test_skill", new)
        mlflow.log_dict(summary, "evaluation.json")
        details.update(summary)

        coverage = report["all"]["model"]["coverage"]
        if low <= 0 or not COVERAGE_LIMITS[0] <= coverage <= COVERAGE_LIMITS[1]:
            mlflow.set_tag("published", "no")
            raise ModelRejected(f"Improvement {low:.1%} to {high:.1%}, coverage {coverage:.0%}")
        final = DurationModel(kind, maturity, governance).fit(tenders, now)
        details["version"] = publish(final, summary, live=not worse)
        mlflow.set_tag("published", "waiting for approval" if worse else "yes")
        if worse:
            raise ModelRejected(
                f"Version {details['version']} removes {new:.1%} of the baseline's loss, but the "
                f"best so far removes {best_so_far:.1%}. The live model stays. To use the new one "
                f"anyway, move the '{LIVE}' alias to it in MLflow."
            )
