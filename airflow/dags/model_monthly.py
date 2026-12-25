"""Retrain the tender duration model every month. It is published only if it passes its test."""

from datetime import datetime

from airflow.sdk import DAG
from procurement_tasks import procurement

with DAG(
    dag_id="model_monthly",
    description="Train, test and publish the tender duration model",
    schedule="0 5 1 * *",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,
    tags=["training"],
):
    procurement("model", "train")
