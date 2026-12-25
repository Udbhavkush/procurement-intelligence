"""Prediction service.

It runs as its own process because LightGBM and PyTorch crash when loaded together.
"""

import time
from datetime import date, timedelta
from functools import lru_cache
from typing import Literal

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from mlflow.exceptions import MlflowException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import Engine, text

from ..db import make_engine
from . import registry
from .models import MIN_EXAMPLES, TARGET_COVERAGE

CHECK_SECONDS = 60
FACTOR_NAMES = {
    "method": "Procurement method",
    "procurement_group": "Category",
    "bid_window_days": "Time allowed for bids",
    "notice_month": "Time of year",
    "log_commitment": "Project size",
    "project_age_days": "Stage of the project",
    "lending_instrument": "Type of financing",
    "environmental_category": "Environmental and social risk",
    "es_risk_rating": "Environmental and social risk",
    "description_length": "Description",
    "readvertised": "Advertised before",
    "several_lots": "Split into lots",
    "project_past_log_days": "This project's past tenders",
    "project_past_count": "This project's past tenders",
}
PROJECT_FACTORS = {
    "Project size",
    "Stage of the project",
    "Type of financing",
    "Environmental and social risk",
    "This project's past tenders",
}
COUNTRY = "Country's past tenders"
PROJECT_COLUMNS = (
    "project_id, country_code, region, lending_instrument, environmental_category, "
    "es_risk_rating, commitment_usd, approval_date"
)


class Tender(BaseModel):
    country_code: str = Field(pattern="^[A-Z]{2}$")
    method: str
    procurement_group: Literal["GO", "CW", "CS", "NC"]
    description: str = Field(default="", max_length=2000)
    project_id: str | None = None
    notice_date: date = Field(default_factory=date.today)
    deadline: date | None = None

    @model_validator(mode="after")
    def deadline_follows_notice(self) -> "Tender":
        if self.deadline and self.deadline <= self.notice_date:
            raise ValueError("The bid deadline must be after the notice date")
        return self


class Factor(BaseModel):
    name: str
    effect_percent: int


class Prediction(BaseModel):
    status: Literal["ok", "not_enough_evidence"]
    reason: str | None = None
    low_days: int | None = None
    typical_days: int | None = None
    high_days: int | None = None
    range_covers_percent: int | None = None
    typical_error_days: int | None = None
    similar_tenders: int = 0
    factors: list[Factor] = []
    assumptions: list[str] = []
    model_version: str


class LiveModel:
    """The published model, reloaded within a minute of a new version being published."""

    def __init__(self) -> None:
        self.version: str | None = None
        self.packaged: registry.PackagedModel | None = None
        self.checked = 0.0

    def get(self) -> tuple[str, registry.PackagedModel]:
        if self.packaged is None or time.monotonic() - self.checked > CHECK_SECONDS:
            try:
                registry.start_tracking()
                if self.packaged is None or registry.live_version() != self.version:
                    self.version, self.packaged = registry.load_live()
            except MlflowException as exc:
                if self.packaged is None:
                    raise HTTPException(503, "No prediction model has been published") from exc
            self.checked = time.monotonic()
        return self.version, self.packaged


live = LiveModel()
app = FastAPI(title="Tender duration predictions")


@lru_cache(maxsize=1)
def database() -> Engine:
    return make_engine()


def load_project(project_id: str) -> dict:
    query = text(f"SELECT {PROJECT_COLUMNS} FROM project WHERE project_id = :id")
    with database().connect() as conn:
        row = conn.execute(query, {"id": project_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, f"Unknown project {project_id}")
    return dict(row)


def describe_factors(contributions: pd.Series, has_project: bool, limit: int = 4) -> list[Factor]:
    names = [FACTOR_NAMES.get(column, COUNTRY) for column in contributions.index]
    grouped = contributions.groupby(names).sum()
    grouped = grouped.reindex(grouped.abs().sort_values(ascending=False).index)
    factors = [
        Factor(name=name, effect_percent=round(100 * float(np.expm1(value))))
        for name, value in grouped.items()
        if has_project or name not in PROJECT_FACTORS
    ]
    return [f for f in factors if abs(f.effect_percent) >= 3][:limit]


def typical_error(evaluation: dict, tender: Tender) -> float:
    by_group = evaluation["median_error_by_group"]
    overall = evaluation["results"]["all"]["model"]["median_error_days"]
    return by_group.get(f"{tender.method} / {tender.procurement_group}", overall)


def predict_tender(tender: Tender, version: str, packaged, project: dict | None) -> Prediction:
    model, evaluation = packaged.model, packaged.evaluation
    group = (tender.method, tender.procurement_group)
    examples = model.examples.get(group, 0)
    reason = None
    if examples < MIN_EXAMPLES:
        reason = (
            f"Only {examples} finished tenders used this method and category, "
            f"and at least {MIN_EXAMPLES} are needed."
        )
    elif tender.country_code not in model.regions.index:
        reason = "No finished tenders are on record for this country."
    if reason:
        return Prediction(
            status="not_enough_evidence",
            reason=reason,
            similar_tenders=examples,
            model_version=version,
        )

    assumptions = []
    deadline = tender.deadline
    if deadline is None:
        window = round(model.typical_window.get(group, 30))
        deadline = tender.notice_date + timedelta(days=window)
        assumptions.append(f"Bidders get {window} days, which is typical for this method.")
    if project is None:
        assumptions.append("No project was given, so its size and past tenders are unknown.")
    row = {
        "project_id": None,
        "region": model.regions[tender.country_code],
        "lending_instrument": None,
        "environmental_category": None,
        "es_risk_rating": None,
        "commitment_usd": None,
        "approval_date": None,
        **(project or {}),
        "country_code": tender.country_code,
        "method": tender.method,
        "procurement_group": tender.procurement_group,
        "description": tender.description,
        "notice_date": tender.notice_date,
        "deadline": deadline,
    }
    frame = pd.DataFrame([row])
    for column in ("notice_date", "deadline", "approval_date"):
        frame[column] = pd.to_datetime(frame[column])
    frame["commitment_usd"] = frame["commitment_usd"].astype(float)
    days = model.predict(frame).iloc[0]
    return Prediction(
        status="ok",
        low_days=round(days["low"]),
        typical_days=round(days["typical"]),
        high_days=round(days["high"]),
        range_covers_percent=round(100 * TARGET_COVERAGE),
        typical_error_days=round(typical_error(evaluation, tender)),
        similar_tenders=examples,
        factors=describe_factors(model.factors(frame).iloc[0], project is not None),
        assumptions=assumptions,
        model_version=version,
    )


@app.get("/health")
def health() -> dict:
    version, packaged = live.get()
    return {"model_version": version, "evaluation": packaged.evaluation}


@app.post("/predict")
def predict(tender: Tender) -> Prediction:
    version, packaged = live.get()
    project = load_project(tender.project_id) if tender.project_id else None
    if project and project["country_code"] != tender.country_code:
        raise HTTPException(422, f"{tender.project_id} is not in {tender.country_code}")
    return predict_tender(tender, version, packaged, project)
