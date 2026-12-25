"""Refresh structured procurement records every day."""

from datetime import datetime, timedelta

from airflow.sdk import DAG
from procurement_tasks import procurement

with DAG(
    dag_id="records_daily",
    description="Projects, contracts, notices, ratings and governance scores",
    schedule="0 1 * * *",
    start_date=datetime(2026, 12, 25),
    catchup=False,
    max_active_runs=1,
    default_args={
        "retries": 2,
        "retry_delay": timedelta(minutes=5),
        "execution_timeout": timedelta(hours=1),
    },
    tags=["ingestion"],
):
    projects = procurement("records", "projects")
    contracts = procurement("records", "contracts")
    projects >> contracts >> procurement("records", "notices") >> procurement("records", "tenders")
    contracts >> procurement("records", "ratings")
    procurement("records", "governance")
