"""Refresh structured procurement records every day.

Tasks call the app's own uv environment, so Airflow's pinned packages never mix with it.
"""

from datetime import datetime, timedelta
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

ROOT = Path(__file__).resolve().parents[2]


def ingest(step: str) -> BashOperator:
    return BashOperator(
        task_id=step,
        bash_command=f"env -u VIRTUAL_ENV uv run --locked procurement ingest {step}",
        cwd=str(ROOT),
    )


with DAG(
    dag_id="records_daily",
    description="Projects, contracts, notices, ratings and governance scores",
    schedule="@daily",
    start_date=datetime(2026, 12, 25),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
    tags=["ingestion"],
):
    projects = ingest("projects")
    contracts = ingest("contracts")
    projects >> contracts >> ingest("notices") >> ingest("tenders")
    contracts >> ingest("ratings")
    ingest("governance")
