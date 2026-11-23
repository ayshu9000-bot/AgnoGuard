"""The database layer: SQLite for tests by default, PostgreSQL on this PC for real use.
PostgreSQL tests run when AGNOGUARD_TEST_POSTGRES_URL points at a server (see conftest.py)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app import pgsetup
from app.config import settings

pg = pytest.mark.skipif(not settings.uses_postgres, reason="set AGNOGUARD_TEST_POSTGRES_URL to run on PostgreSQL")


def test_tests_never_use_the_real_database():
    url = settings.sqlalchemy_url
    assert "agnoguard-test-" in url or "agnoguard_test_" in url, "tests must use a throwaway database"


def test_database_container_is_local_and_locked_down(tmp_path: Path):
    args = pgsetup.create_args(tmp_path / "pg.env")
    joined = " ".join(args)
    assert f"--publish 127.0.0.1:{pgsetup.PORT}:5432" in joined  # this PC only
    assert "--cap-drop ALL" in joined and "--security-opt no-new-privileges" in joined
    assert "--restart unless-stopped" in joined  # comes back with Docker Desktop
    assert f"type=volume,source={pgsetup.VOLUME}" in joined and "type=bind" not in joined
    assert "--env-file" in args and not any("POSTGRES_PASSWORD" in a for a in args)  # password never on the command line
    assert pgsetup.IMAGE == "postgres:16.6-alpine"
    assert "agnoguard.instance" not in joined  # sandbox cleanup never removes it


def test_env_url_is_replaced_not_duplicated(tmp_path: Path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("AGNOGUARD_AI_API_KEY=keep-me\n# AGNOGUARD_DATABASE_URL=\nOTHER=1\n", encoding="utf-8")
    monkeypatch.setattr(pgsetup, "ENV_FILE", env)
    pgsetup._write_env_url("postgresql+psycopg://a:b@127.0.0.1:5433/x")
    pgsetup._write_env_url("postgresql+psycopg://a:c@127.0.0.1:5433/x")
    text = env.read_text(encoding="utf-8")
    assert text.count("AGNOGUARD_DATABASE_URL=") == 1 and "a:c@" in text
    assert "AGNOGUARD_AI_API_KEY=keep-me" in text and "OTHER=1" in text
    assert pgsetup._env_url() == "postgresql+psycopg://a:c@127.0.0.1:5433/x"


def test_where_never_shows_the_password(monkeypatch):
    from pydantic import SecretStr

    from app import db

    monkeypatch.setattr(settings, "database_url", SecretStr("postgresql+psycopg://u:hunter2-secret@127.0.0.1:5433/agnoguard"))
    assert db.where() == "PostgreSQL 127.0.0.1:5433/agnoguard"
    assert "hunter2" not in repr(settings.database_url)


@pg
def test_migrations_match_the_models(client):
    """Every model change needs a migration: after `upgrade head` (app start), an autogenerate
    comparison must find nothing."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.db import Base, engine

    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == [], diff


@pg
def test_postgres_keeps_utc_times_and_enforces_lengths(client):
    from sqlalchemy.exc import DataError

    from app.db import SessionLocal
    from app.models import AuditLog

    with SessionLocal() as db:
        row = AuditLog(actor="test", action="db.check", ts=datetime(2026, 11, 23, 10, 0, tzinfo=UTC))
        db.add(row)
        db.commit()
        db.refresh(row)
        assert row.ts == datetime(2026, 11, 23, 10, 0, tzinfo=UTC) and row.ts.tzinfo is not None
        db.add(AuditLog(actor="x" * 65, action="too.long"))
        with pytest.raises(DataError):  # unlike SQLite, PostgreSQL refuses values longer than the column
            db.commit()
        db.rollback()
