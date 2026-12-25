from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from itertools import batched

from sqlalchemy import Connection, Engine, Table, create_engine, insert, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from .config import Settings
from .models import IngestRun


def make_engine(database: str | None = None) -> Engine:
    return create_engine(Settings().database_url(database))


def create_database(name: str) -> None:
    """Create a database for a tool on the project's server, unless it is already there."""
    admin = make_engine().execution_options(isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}
        )
        if not exists:
            conn.execute(text(f"CREATE DATABASE {name}"))


def upsert(conn: Connection, table: Table, rows: Iterable[dict]) -> int:
    """Insert or update rows by primary key."""
    keys = [c.name for c in table.primary_key]
    count = 0
    for batch in batched(rows, 1000):
        stmt = pg_insert(table)
        changed = {c: stmt.excluded[c] for c in batch[0] if c not in keys}
        if changed:
            stmt = stmt.on_conflict_do_update(index_elements=keys, set_=changed)
        else:
            stmt = stmt.on_conflict_do_nothing()
        conn.execute(stmt, list(batch))
        count += len(batch)
    return count


@contextmanager
def record_run(engine: Engine, step: str) -> Iterator[dict]:
    """Log a step's outcome, including failures, for the data health page."""
    details: dict = {}
    with engine.begin() as conn:
        run_id = conn.scalar(
            insert(IngestRun).values(step=step, status="running").returning(IngestRun.run_id)
        )

    def finish(status: str) -> None:
        with engine.begin() as conn:
            conn.execute(
                update(IngestRun)
                .where(IngestRun.run_id == run_id)
                .values(status=status, finished_at=datetime.now(UTC), details=details)
            )

    try:
        yield details
    except BaseException as exc:
        details["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        finish("failed")
        raise
    finish("succeeded")
