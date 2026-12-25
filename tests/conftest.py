from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from procurement.db import make_engine

TEST_DATABASE = "procurement_test"


@pytest.fixture(scope="session")
def engine():
    admin = make_engine().execution_options(isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DATABASE}"))
        conn.execute(text(f"CREATE DATABASE {TEST_DATABASE}"))
    engine = make_engine(TEST_DATABASE)
    config = Config(Path(__file__).resolve().parents[1] / "alembic.ini")
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    yield engine
    engine.dispose()
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE {TEST_DATABASE}"))


@pytest.fixture
def conn(engine):
    with engine.connect() as connection:
        yield connection
        connection.rollback()
