"""The agent platform migrations (0003 to 0005) on real PostgreSQL, from the previous version, with data.

Each test builds its own throwaway database (created and dropped here). Your own database is never opened.
Skipped unless AGNOGUARD_TEST_POSTGRES_URL points at a PostgreSQL server you own (see docs/database.md)."""

import os
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import alembic_config

from .conftest import _fresh_postgres

SERVER = os.environ.get("AGNOGUARD_TEST_POSTGRES_URL", "")
pytestmark = pytest.mark.skipif(not SERVER, reason="set AGNOGUARD_TEST_POSTGRES_URL to run on PostgreSQL")


@pytest.fixture
def scratch():
    import psycopg  # noqa: PLC0415
    from sqlalchemy.engine import make_url  # noqa: PLC0415

    url, name = _fresh_postgres(SERVER)
    engine = create_engine(url)
    yield engine
    engine.dispose()
    server = make_url(SERVER)
    with psycopg.connect(host=server.host, port=server.port, user=server.username, password=server.password, dbname=server.database or "postgres", autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def migrate(engine, revision, down=False):
    with engine.begin() as conn:
        (command.downgrade if down else command.upgrade)(alembic_config(conn), revision)


def version(engine):
    with engine.connect() as c:
        return c.execute(text("select version_num from alembic_version")).scalar()


def counts(engine, tables):
    with engine.connect() as c:
        return {t: c.execute(text(f"select count(*) from {t}")).scalar() for t in tables}


LEGACY_TABLES = ["products", "assessments", "test_runs", "test_results", "audit_log"]


def seed_legacy(engine):
    """Records as they exist at version 0002, written through the same models the app used then."""
    from app.models import Assessment, AuditLog, Product, TestResult, TestRun  # noqa: PLC0415

    with Session(engine) as s:
        keep, other = Product(name="Legacy product", source_type="zip", owner_id="u1"), Product(name="Another", source_type="github", owner_id="u1")
        s.add_all([keep, other])
        s.flush()
        run = TestRun(product_id=keep.id, capability="api", status="completed", target_url="http://legacy.example", owner_id="u1", summary={"passed": 1})
        s.add_all([Assessment(product_id=keep.id, checks=["api", "security"], owner_email="owner@example.com", owner_id="u1", workflow=[{"capability": "api"}]), run, AuditLog(actor="u1", action="legacy.event")])
        s.flush()
        s.add(TestResult(run_id=run.id, product_id=keep.id, capability="api", name="legacy result", status="passed"))
        s.commit()
        return keep.id, other.id


def test_upgrading_from_the_previous_version_keeps_every_existing_record(scratch):
    migrate(scratch, "0002")
    assert version(scratch) == "0002" and "agent_runs" not in inspect(scratch).get_table_names()
    keep_id, _ = seed_legacy(scratch)
    before = counts(scratch, LEGACY_TABLES)
    with scratch.connect() as c:
        legacy = c.execute(text("select name, owner_id from products order by name")).all(), c.execute(text("select owner_email, workflow from assessments")).all()

    migrate(scratch, "head")

    assert version(scratch) == "0005"
    assert counts(scratch, LEGACY_TABLES) == before  # nothing lost, nothing added
    with scratch.connect() as c:
        assert (c.execute(text("select name, owner_id from products order by name")).all(), c.execute(text("select owner_email, workflow from assessments")).all()) == legacy
        assert c.execute(text("select name from test_results")).scalar() == "legacy result"
    names = set(inspect(scratch).get_table_names())
    assert {"agent_configs", "agent_runs", "agent_tool_calls", "agent_eval_metrics"} <= names
    assert counts(scratch, ["agent_configs", "agent_runs", "agent_tool_calls", "agent_eval_metrics"]) == dict.fromkeys(["agent_configs", "agent_runs", "agent_tool_calls", "agent_eval_metrics"], 0)
    assert keep_id


def test_the_new_constraints_indexes_and_links_exist(scratch):
    migrate(scratch, "head")
    insp = inspect(scratch)
    runs_unique = {u["name"]: u["column_names"] for u in insp.get_unique_constraints("agent_runs")}
    assert runs_unique["uq_agent_run_idempotency"] == ["owner_id", "agent_id", "idempotency_key"]
    assert {u["name"] for u in insp.get_unique_constraints("agent_configs")} >= {"uq_agent_product_config"}
    global_ix = next(i for i in insp.get_indexes("agent_configs") if i["name"] == "uq_agent_config_global")
    assert global_ix["unique"] and global_ix["column_names"] == ["agent_id"]
    for table, column in (("agent_runs", "product_id"), ("agent_tool_calls", "run_id"), ("agent_eval_metrics", "run_id"), ("agent_configs", "product_id")):
        fk = next(f for f in insp.get_foreign_keys(table) if column in f["constrained_columns"])
        assert fk["options"].get("ondelete") == "CASCADE", (table, column)
    assert {"agent_id", "status", "created_at", "product_id"} <= {c for i in insp.get_indexes("agent_runs") for c in i["column_names"]}


def test_new_execution_records_and_their_rules_work_on_the_upgraded_database(scratch):
    from app.models import AgentConfig, AgentEvalMetric, AgentRun, AgentToolCall, Product  # noqa: PLC0415

    migrate(scratch, "0002")
    keep_id, other_id = seed_legacy(scratch)
    migrate(scratch, "head")

    def attempt(add):
        with Session(scratch) as s:
            add(s)
            s.commit()

    with Session(scratch) as s:  # a run on a product that existed before the upgrade, with its tool call and metric
        run = AgentRun(agent_id="testing-agent", product_id=keep_id, input_payload={"request": "x"}, owner_id="u1", idempotency_key="k1", status="completed")
        s.add(run)
        s.flush()
        s.add_all([AgentToolCall(run_id=run.id, tool_name="filesystem_tool", arguments={}, duration_ms=3), AgentEvalMetric(run_id=run.id, task_completed=True, latency_ms=5)])
        s.add(AgentConfig(agent_id="testing-agent", product_id=keep_id, max_tokens=999, updated_by="u1"))
        s.add(AgentRun(agent_id="testing-agent", product_id=other_id, input_payload={}, owner_id="u1"))
        s.commit()

    with pytest.raises(IntegrityError):  # the same person, agent and key: one run
        attempt(lambda s: s.add(AgentRun(agent_id="testing-agent", input_payload={}, owner_id="u1", idempotency_key="k1")))
    attempt(lambda s: s.add(AgentRun(agent_id="testing-agent", input_payload={}, owner_id="u2", idempotency_key="k1")))  # another person
    attempt(lambda s: s.add(AgentRun(agent_id="other-agent", input_payload={}, owner_id="u1", idempotency_key="k1")))  # another agent
    attempt(lambda s: s.add_all([AgentRun(agent_id="testing-agent", input_payload={}, owner_id="u1"), AgentRun(agent_id="testing-agent", input_payload={}, owner_id="u1")]))  # no key: any number

    with pytest.raises(IntegrityError):  # one configuration per agent and product
        attempt(lambda s: s.add(AgentConfig(agent_id="testing-agent", product_id=keep_id, updated_by="u1")))
    attempt(lambda s: s.add(AgentConfig(agent_id="testing-agent", product_id=None, updated_by="u1")))  # global
    with pytest.raises(IntegrityError):  # and one global configuration per agent (this is what 0005 adds)
        attempt(lambda s: s.add(AgentConfig(agent_id="testing-agent", product_id=None, updated_by="u1")))
    attempt(lambda s: s.add(AgentConfig(agent_id="other-agent", product_id=None, updated_by="u1")))

    with pytest.raises(IntegrityError):  # a run cannot point at a product that does not exist
        attempt(lambda s: s.add(AgentRun(agent_id="testing-agent", product_id="prd_missing", input_payload={}, owner_id="u1")))

    with Session(scratch) as s:  # deleting a product removes what hangs off it, and only that
        s.delete(s.get(Product, keep_id))
        s.commit()
    after = counts(scratch, ["agent_tool_calls", "agent_eval_metrics"])
    assert after == {"agent_tool_calls": 0, "agent_eval_metrics": 0}
    with scratch.connect() as c:
        assert c.execute(text("select count(*) from agent_runs where product_id = :p"), {"p": keep_id}).scalar() == 0
        assert c.execute(text("select count(*) from agent_configs where product_id = :p"), {"p": keep_id}).scalar() == 0
        assert c.execute(text("select count(*) from agent_runs where product_id = :p"), {"p": other_id}).scalar() == 1  # the other product's run stays
        assert c.execute(text("select count(*) from products")).scalar() == 1


def test_going_back_and_forward_keeps_the_data(scratch):
    migrate(scratch, "head")
    keep_id, _ = seed_legacy(scratch)
    from app.models import AgentConfig, AgentRun  # noqa: PLC0415

    with Session(scratch) as s:
        s.add_all([AgentRun(agent_id="testing-agent", product_id=keep_id, input_payload={"a": 1}, owner_id="u1", idempotency_key="k"), AgentConfig(agent_id="testing-agent", product_id=None, max_tokens=777, updated_by="u1")])
        s.commit()
    migrate(scratch, "0003", down=True)
    assert version(scratch) == "0003"
    assert counts(scratch, ["agent_runs", "agent_configs"]) == {"agent_runs": 1, "agent_configs": 1}
    migrate(scratch, "head")
    assert version(scratch) == "0005" and counts(scratch, ["agent_runs", "agent_configs"]) == {"agent_runs": 1, "agent_configs": 1}
    with scratch.connect() as c:
        assert c.execute(text("select max_tokens from agent_configs")).scalar() == 777


def test_upgrading_a_database_that_already_has_duplicate_global_configs_keeps_the_newest(scratch):
    """Before 0005 the database allowed two global rows per agent. They can only come from two saves at once."""
    from app.models import AgentConfig  # noqa: PLC0415

    migrate(scratch, "0004")
    now = datetime.now(UTC)
    with Session(scratch) as s:
        s.add_all(
            [
                AgentConfig(agent_id="testing-agent", product_id=None, max_tokens=1000, updated_by="a", updated_at=now - timedelta(minutes=5)),
                AgentConfig(agent_id="testing-agent", product_id=None, max_tokens=2000, updated_by="b", updated_at=now),
                AgentConfig(agent_id="other-agent", product_id=None, max_tokens=3000, updated_by="c", updated_at=now),
            ]
        )
        s.commit()
    assert counts(scratch, ["agent_configs"]) == {"agent_configs": 3}
    migrate(scratch, "head")
    with scratch.connect() as c:
        rows = dict(c.execute(text("select agent_id, max_tokens from agent_configs")).all())
    assert rows == {"testing-agent": 2000, "other-agent": 3000}  # the newest of the pair, and the lone row untouched
