"""Start Airflow with this project's settings. Airflow runs from its own uv environment."""

import os

from .config import ROOT, Settings
from .db import create_database

DATABASE = "airflow"
HOME = ROOT / "airflow"


def environment() -> dict[str, str]:
    # Airflow needs psycopg2 here, and derives its async connection from the same address.
    database = Settings().database_url(DATABASE).set(drivername="postgresql+psycopg2")
    settings = {
        "AIRFLOW_HOME": str(HOME),
        "AIRFLOW__DATABASE__SQL_ALCHEMY_CONN": database.render_as_string(hide_password=False),
        "AIRFLOW__CORE__LOAD_EXAMPLES": "False",
        # Several of these jobs load machine learning models, so few may run at once on a laptop.
        "AIRFLOW__CORE__PARALLELISM": "3",
        "AIRFLOW__API__HOST": "127.0.0.1",
        "AIRFLOW__API__WORKERS": "1",
        # Without this, macOS can kill the processes Airflow forks for its tasks.
        "OBJC_DISABLE_INITIALIZE_FORK_SAFETY": "YES",
    }
    inherited = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    return {**inherited, **settings}


def run_airflow(arguments: list[str]) -> None:
    """Replace this process with an Airflow command."""
    create_database(DATABASE)
    command = ["uv", "run", "--locked", "--project", str(HOME), "airflow", *arguments]
    os.execvpe(command[0], command, environment())
