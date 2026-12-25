"""Store and load models in MLflow, which keeps its records in its own PostgreSQL database."""

import os
import sys

import mlflow
import pandas as pd
from mlflow import MlflowClient
from sqlalchemy import text

from ..config import Settings
from ..db import make_engine
from .models import DurationModel

DATABASE = "mlflow"
EXPERIMENT = "tender-duration"
MODEL = "tender-duration"
LIVE = "champion"


class PackagedModel(mlflow.pyfunc.PythonModel):
    def __init__(self, model: DurationModel, evaluation: dict):
        self.model = model
        self.evaluation = evaluation

    def predict(self, context, model_input: pd.DataFrame, params=None) -> pd.DataFrame:
        return self.model.predict(model_input)


def tracking_uri() -> str:
    return Settings().database_url(DATABASE).render_as_string(hide_password=False)


def start_tracking() -> None:
    admin = make_engine().execution_options(isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        query = text("SELECT 1 FROM pg_database WHERE datname = :name")
        if not conn.scalar(query, {"name": DATABASE}):
            conn.execute(text(f"CREATE DATABASE {DATABASE}"))
    mlflow.set_tracking_uri(tracking_uri())
    if mlflow.get_experiment_by_name(EXPERIMENT) is None:
        folder = Settings().data_dir / "mlflow"
        mlflow.create_experiment(EXPERIMENT, artifact_location=folder.as_uri())
    mlflow.set_experiment(EXPERIMENT)


def publish(model: DurationModel, evaluation: dict) -> int:
    info = mlflow.pyfunc.log_model(
        name="model",
        python_model=PackagedModel(model, evaluation),
        registered_model_name=MODEL,
        # The model only runs inside this project's locked environment.
        pip_requirements=["procurement-ai"],
    )
    version = info.registered_model_version
    MlflowClient().set_registered_model_alias(MODEL, LIVE, version)
    return int(version)


def live_version() -> str:
    return str(MlflowClient().get_model_version_by_alias(MODEL, LIVE).version)


def load_live() -> tuple[str, PackagedModel]:
    version = live_version()
    loaded = mlflow.pyfunc.load_model(f"models:/{MODEL}/{version}")
    return version, loaded.unwrap_python_model()


def open_dashboard() -> None:
    """Replace this process with the MLflow web interface on port 5001 (macOS uses 5000)."""
    start_tracking()
    # Passed as a variable so the password does not appear in the process list.
    environment = {**os.environ, "MLFLOW_BACKEND_STORE_URI": tracking_uri()}
    arguments = [sys.executable, "-m", "mlflow", "server", "--port", "5001"]
    os.execve(sys.executable, arguments, environment)
