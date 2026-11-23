"""Alembic environment. The connection is passed in by app.db (never a URL in a config file)."""

from alembic import context

from app import models  # noqa: F401  (register tables)
from app.db import Base, engine

config = context.config
connection = config.attributes.get("connection")


def _run(conn) -> None:
    context.configure(connection=conn, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


if connection is not None:
    _run(connection)
else:  # `alembic` command line: use the app's own engine
    with engine.begin() as conn:
        _run(conn)
