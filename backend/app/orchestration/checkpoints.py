"""Checkpointer selection: durable Postgres on PostgreSQL, in-memory otherwise (tests/dev).

PostgresSaver is multi-worker safe: every worker shares the same checkpoint tables and the
agent_workflow_runs row claims each step. Tables are created by Alembic migration 0006 —
setup() is never called at runtime. from_conn_string() is a context manager that owns its
connection pool; we enter it once and keep it for the process lifetime.
"""

import atexit
from functools import lru_cache
from typing import Any

from app.config import settings

_HELD: list[Any] = []  # keep the PostgresSaver context managers alive


@lru_cache(maxsize=1)
def get_checkpointer() -> Any:
    if settings.uses_postgres:
        from langgraph.checkpoint.postgres import PostgresSaver

        # psycopg conninfo, not the SQLAlchemy URL (which carries the +psycopg dialect tag).
        url = settings.sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://", 1)
        cm = PostgresSaver.from_conn_string(url)
        saver = cm.__enter__()
        _HELD.append(cm)
        atexit.register(cm.__exit__, None, None, None)
        return saver
    from langgraph.checkpoint.memory import InMemorySaver

    return InMemorySaver()
