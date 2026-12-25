"""Find new reports every week, then split, embed and link them to contracts."""

from datetime import datetime, timedelta

from airflow.sdk import DAG, chain
from procurement_tasks import procurement

with DAG(
    dag_id="reports_weekly",
    description="Project reports, passages, embeddings and evidence links",
    schedule="0 3 * * 0",  # Sunday, after that day's records
    start_date=datetime(2026, 12, 20),
    catchup=False,
    max_active_runs=1,
    default_args={
        "retries": 1,
        "retry_delay": timedelta(minutes=5),
        "execution_timeout": timedelta(hours=3),
    },
    tags=["ingestion"],
):
    chain(
        *(
            procurement("reports", step)
            for step in ("catalog", "convert", "passages", "embeddings", "links")
        )
    )
