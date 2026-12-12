import logging
import time
from collections.abc import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import BACKEND_DIR, settings

log = logging.getLogger("agnoguard.db")

settings.ensure_dirs()

if settings.uses_postgres:
    # Times are stored as UTC; the session time zone makes that explicit.
    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True, pool_size=10, max_overflow=10, connect_args={"options": "-c timezone=utc", "connect_timeout": 5})
else:
    engine = create_engine(settings.sqlalchemy_url, connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


MIGRATIONS_DIR = BACKEND_DIR / "migrations"
PG_CONTAINER = "agnoguard-postgres"  # created by `python -m app.pgsetup`


def where() -> str:
    """The database, for messages: host, port and name, never the password."""
    if not settings.uses_postgres:
        return "SQLite"
    u = make_url(settings.sqlalchemy_url)
    return f"PostgreSQL {u.host}:{u.port}/{u.database}"


def _reachable() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("select 1"))
        return True
    except Exception:
        return False


def wait_for_database(timeout_s: float = 60) -> None:
    """PostgreSQL runs in Docker on this PC. If it isn't answering, start its container (Docker
    Desktop must be running) and wait. Fails with a clear message instead of a stack trace."""
    if not settings.uses_postgres or _reachable():
        return
    from .sandbox import docker  # late import: docker reads settings only

    try:
        started = docker.run(["start", PG_CONTAINER], timeout=60).returncode == 0
    except Exception:
        started = False
    deadline = time.monotonic() + timeout_s
    while started and time.monotonic() < deadline:
        if _reachable():
            log.info("Started the database container %s", PG_CONTAINER)
            return
        time.sleep(1)
    raise RuntimeError(f"Can't reach the database ({where()}). Start Docker Desktop, then start AgnoGuard again.")


def alembic_config(connection=None):
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.attributes["connection"] = connection
    return cfg


def _sync_sqlite_columns() -> None:
    """Safely adds missing columns to existing SQLite tables when models evolve."""
    with engine.begin() as conn:
        for table_name, table in Base.metadata.tables.items():
            res = conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
            existing_cols = {row[1] for row in res}
            if not existing_cols:
                continue
            for col in table.columns:
                if col.name not in existing_cols:
                    col_type = col.type.compile(engine.dialect)
                    default_clause = ""
                    if col.server_default is not None:
                        arg = getattr(col.server_default, "arg", None)
                        if isinstance(arg, str):
                            default_clause = f" DEFAULT '{arg}'"
                    elif col.default is not None and getattr(col.default, "arg", None) is not None:
                        arg = getattr(col.default, "arg", None)
                        if isinstance(arg, str):
                            default_clause = f" DEFAULT '{arg}'"
                    log.info("SQLite auto-migration: adding column %s.%s (%s)", table_name, col.name, col_type)
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col.name} {col_type}{default_clause}"))


def init_db() -> None:
    from . import models  # noqa: F401  (register tables)

    if not settings.uses_postgres:  # SQLite (tests, or no database configured): tables from the models
        Base.metadata.create_all(engine)
        _sync_sqlite_columns()
        with engine.begin() as conn:
            conn.execute(text("insert or ignore into audit_head (id, seq, entry_hash) values (1, 0, :start)"), {"start": "0" * 64})
        return
    wait_for_database()
    from alembic import command

    with engine.begin() as conn:  # every schema change is a migration in backend/migrations
        command.upgrade(alembic_config(conn), "head")


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

