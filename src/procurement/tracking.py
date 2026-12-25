"""MLflow set-up. Its records live in their own database on the project's PostgreSQL server."""

import mlflow
from sqlalchemy import text

from .config import Settings
from .db import make_engine

DATABASE = "mlflow"


def uri() -> str:
    return Settings().database_url(DATABASE).render_as_string(hide_password=False)


def start(experiment: str) -> None:
    admin = make_engine().execution_options(isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        query = text("SELECT 1 FROM pg_database WHERE datname = :name")
        if not conn.scalar(query, {"name": DATABASE}):
            conn.execute(text(f"CREATE DATABASE {DATABASE}"))
    mlflow.set_tracking_uri(uri())
    if mlflow.get_experiment_by_name(experiment) is None:
        folder = Settings().data_dir / "mlflow"
        mlflow.create_experiment(experiment, artifact_location=folder.as_uri())
    mlflow.set_experiment(experiment)
