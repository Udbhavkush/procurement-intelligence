"""Store and load models in MLflow, which keeps its records in its own PostgreSQL database."""

import os
import sys

import mlflow
import pandas as pd
from mlflow import MlflowClient
from mlflow.exceptions import MlflowException

from .. import tracking
from .models import DurationModel

EXPERIMENT = "tender-duration"
MODEL = "tender-duration"
LIVE = "champion"


class PackagedModel(mlflow.pyfunc.PythonModel):
    def __init__(self, model: DurationModel, evaluation: dict):
        self.model = model
        self.evaluation = evaluation

    def predict(self, context, model_input: pd.DataFrame, params=None) -> pd.DataFrame:
        return self.model.predict(model_input)


def start_tracking() -> None:
    tracking.start(EXPERIMENT)


def publish(model: DurationModel, evaluation: dict, live: bool = True) -> int:
    """Store a model. With live=False it waits for a person to move the alias to it in MLflow."""
    info = mlflow.pyfunc.log_model(
        name="model",
        python_model=PackagedModel(model, evaluation),
        registered_model_name=MODEL,
        # The model only runs inside this project's locked environment.
        pip_requirements=["procurement-ai"],
    )
    version = info.registered_model_version
    if live:
        MlflowClient().set_registered_model_alias(MODEL, LIVE, version)
    return int(version)


def live_version() -> str:
    return str(MlflowClient().get_model_version_by_alias(MODEL, LIVE).version)


def load_live() -> tuple[str, PackagedModel]:
    version = live_version()
    loaded = mlflow.pyfunc.load_model(f"models:/{MODEL}/{version}")
    return version, loaded.unwrap_python_model()


def live_evaluation() -> dict | None:
    """How the live model did in its own test, or None before the first one is published."""
    try:
        return load_live()[1].evaluation
    except MlflowException as exc:
        # MLflow uses the first code when there is no model, the second when none has the alias.
        if exc.error_code not in ("RESOURCE_DOES_NOT_EXIST", "INVALID_PARAMETER_VALUE"):
            raise
        return None


def open_dashboard() -> None:
    """Replace this process with the MLflow web interface on port 5001 (macOS uses 5000)."""
    start_tracking()
    # Passed as a variable so the password does not appear in the process list.
    environment = {**os.environ, "MLFLOW_BACKEND_STORE_URI": tracking.uri()}
    arguments = [sys.executable, "-m", "mlflow", "server", "--port", "5001"]
    os.execve(sys.executable, arguments, environment)
