import subprocess
import sys

from procurement import scheduler


def test_airflow_gets_its_own_database_and_leaves_the_app_environment(monkeypatch):
    monkeypatch.setenv("VIRTUAL_ENV", "/somewhere")
    env = scheduler.environment()
    assert env["AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"].endswith("/airflow")
    assert env["AIRFLOW__API__HOST"] == "127.0.0.1"
    assert "VIRTUAL_ENV" not in env


def test_a_stopped_task_is_recorded_as_failed():
    code = """
import os, signal, sys
sys.argv = ["procurement", "records", "projects"]
from procurement import cli, db
from procurement.ingest import records
cli.make_engine = lambda: None
def step(engine):
    try:
        os.kill(os.getpid(), signal.SIGTERM)
        signal.pause()
    except BaseException as exc:
        print(type(exc).__name__)
        raise
records.STEPS["projects"] = step
cli.main()
"""
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60
    )
    assert result.stdout.strip() == "SystemExit", result.stderr
    assert result.returncode == 143
