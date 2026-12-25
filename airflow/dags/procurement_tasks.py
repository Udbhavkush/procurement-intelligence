"""Run the app's commands from Airflow.

Tasks use the app's own uv environment, so Airflow's pinned packages never mix with it.
"""

from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator

ROOT = Path(__file__).resolve().parents[2]


def procurement(group: str, step: str, **options) -> BashOperator:
    return BashOperator(
        task_id=step,
        bash_command=f"env -u VIRTUAL_ENV uv run --locked procurement {group} {step}",
        cwd=str(ROOT),
        **options,
    )
