from alembic import context

from procurement.db import make_engine
from procurement.models import Base

engine = context.config.attributes.get("engine") or make_engine()
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
