"""Read new procurement plans every week. The early warnings and tender checks rest on them."""

from datetime import datetime, timedelta

from airflow.sdk import DAG
from procurement_tasks import procurement

with DAG(
    dag_id="plans_weekly",
    description="Procurement plans: planned purchases, estimates, delays and cancellations",
    schedule="0 2 * * 0",  # Sunday, after that day's records and before the reports
    start_date=datetime(2026, 12, 27),
    catchup=False,
    max_active_runs=1,
    default_args={
        "retries": 1,
        "retry_delay": timedelta(minutes=5),
        "execution_timeout": timedelta(hours=3),
    },
    tags=["ingestion"],
):
    procurement("plans", "catalog") >> procurement("plans", "entries")
