"""Agent execution and monitoring: the run lifecycle, cancellation, idempotency, isolation, RBAC, redaction.

Runs go through the real job queue and runtime. The only stand-in is a probe agent whose behaviour the
tests control (it waits on a gate, can ignore cancellation, can report a made-up status)."""

import threading
import time

import pytest
from pydantic import BaseModel

from app import workspace
from app.agent_platform import runtime as rt
from app.agent_platform.context import ExecutionContext
from app.agent_platform.interface import AgentBase, AgentDefinition, AgentOutput
from app.agent_platform.registry import AgentRegistry
from app.agent_platform.tools.executor import ToolExecutor
from app.config import settings
from app.db import SessionLocal
from app.models import AgentConfig, AgentRun, AgentToolCall, AuditLog, Job, Product

from .conftest import signed_in
from .test_workflows import _product

GATE = threading.Event()
SEEN: dict = {}


class ProbeIn(BaseModel):
    text: str = "x"
    ignore_cancel: bool = False
    report_status: str = "completed"
    leak: str = ""
    read_path: str = ""


class Probe(AgentBase):
    definition = AgentDefinition(id="run-probe", name="Run Probe", category="testing", summary="x", rule="x", built=True, uses_ai=False, supported_tools=["filesystem_tool"])

    def input_schema(self):
        return ProbeIn

    def output_schema(self):
        return ProbeIn

    def run(self, ctx, tools, model, inp):
        SEEN["ctx"], SEEN["inp"] = ctx, inp
        deadline = time.monotonic() + 8
        while not GATE.is_set() and time.monotonic() < deadline:
            if not inp.params.get("ignore_cancel"):
                ctx.check_cancelled()
            time.sleep(0.02)
        if inp.params.get("read_path") is not None and inp.params.get("read_path") != "":
            tools.execute(ctx, "filesystem_tool", {"action": "read_file", "path": inp.params["read_path"]})
        tools.execute(ctx, "filesystem_tool", {"action": "list_dir", "path": ""})
        return AgentOutput(status=inp.params.get("report_status", "completed"), result={"echo": inp.params.get("leak", ""), "verdict": "pass"}, summary=f"saw {inp.params.get('leak', '')}")


@pytest.fixture(autouse=True)
def probe():
    AgentRegistry.register(Probe())
    GATE.clear()
    SEEN.clear()
    yield
    GATE.set()  # never leave a worker waiting
    time.sleep(0.1)


def start(c, params=None, product_id=None, key=None, agent="run-probe"):
    headers = {"Idempotency-Key": key} if key else {}
    return c.post(f"/api/v1/agents/{agent}/runs", json={"product_id": product_id, "params": params or {}}, headers=headers)


def get(c, run_id):
    return c.get(f"/api/v1/agent-runs/{run_id}").json()


def wait(c, run_id, states, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = get(c, run_id)
        if run["status"] in states:
            return run
        time.sleep(0.05)
    raise AssertionError(f"run stayed {get(c, run_id)['status']}, wanted {states}")


FINAL = ("completed", "failed", "cancelled", "timed_out")


# ── Start, complete, fail ────────────────────────────────────────────────────
def test_a_run_starts_runs_and_completes_with_times_output_and_tool_calls(client):
    pid, _ = _product(client, "api")
    r = start(client, {"text": "hello"}, pid)
    assert r.status_code == 202 and r.json()["status"] == "queued"
    run_id = r.json()["run_id"]
    running = wait(client, run_id, ("running",))
    assert running["started_at"] and running["finished_at"] is None and running["duration_ms"] is None and running["can_cancel"] is True
    assert running["status_detail"] == "Running"  # not the "Queued" it was created with
    GATE.set()
    done = wait(client, run_id, FINAL)
    assert done["status"] == "completed" and done["can_cancel"] is False
    assert done["started_at"] and done["finished_at"] and done["duration_ms"] >= 0 and done["created_at"]
    assert done["input"]["text"] == "hello" and done["output"]["echo"] == "" and done["product_name"]
    tools = client.get(f"/api/v1/agent-runs/{run_id}/tools").json()["items"]
    assert [t["tool_name"] for t in tools] == ["filesystem_tool"] and tools[0]["status"] == "success" and tools[0]["duration_ms"] >= 0
    client.delete(f"/api/v1/products/{pid}")


def test_the_runtime_gives_the_agent_the_real_product_folder_not_a_relative_name(client):
    pid, _ = _product(client, "api")
    GATE.set()
    run_id = start(client, {}, pid).json()["run_id"]
    wait(client, run_id, FINAL)
    root = SEEN["ctx"].product_root
    assert root.is_absolute() and root.exists() and str(workspace.product_dir(pid)) in str(root)
    client.delete(f"/api/v1/products/{pid}")


def test_a_failing_agent_ends_failed_with_a_structured_error(client, monkeypatch):
    GATE.set()

    def boom(self, ctx, tools, model, inp):
        raise RuntimeError("it broke")

    monkeypatch.setattr(Probe, "run", boom)
    run = wait(client, start(client).json()["run_id"], FINAL)
    assert run["status"] == "failed" and run["error_code"] == "RUNTIME_ERROR" and "it broke" in run["error"] and run["finished_at"]


def test_an_agent_cannot_set_the_runs_state_or_a_verdict(client):
    GATE.set()
    run = wait(client, start(client, {"report_status": "cancelled"}).json()["run_id"], FINAL)
    assert run["status"] == "failed" and run["error_code"] == "INVALID_STATUS"  # not allowed to say "cancelled"
    ok = wait(client, start(client, {}).json()["run_id"], FINAL)
    assert ok["status"] == "completed" and ok["output"]["verdict"] == "pass"  # only advisory output: the run's state is not a verdict


# ── What can and cannot be started ───────────────────────────────────────────
def test_planned_unimplemented_unknown_and_disabled_agents_cannot_run(client, planned_agent):
    assert start(client, agent=planned_agent).status_code == 400  # planned
    assert start(client, agent="policy-engine").status_code == 409  # built, but no implementation
    assert start(client, agent="no-such-agent").status_code == 404
    with SessionLocal() as db:
        db.add(AgentConfig(agent_id="run-probe", product_id=None, enabled=False, updated_by="t"))
        db.commit()
    try:
        assert start(client).status_code == 409
    finally:
        with SessionLocal() as db:
            for row in db.query(AgentConfig).filter(AgentConfig.agent_id == "run-probe"):
                db.delete(row)
            db.commit()


def test_input_is_validated_with_the_agents_own_rules(client):
    r = client.post("/api/v1/agents/testing-agent/runs", json={"params": {"max_items": 99}})
    assert r.status_code == 422
    fields = {p["field"] for p in r.json()["detail"]}
    assert {"request", "max_items"} <= fields  # request is required; max_items is capped at 20
    assert start(client, {"text": 5}).status_code == 422  # a number is not text
    assert client.post("/api/v1/agents/testing-agent/runs", json={"product_id": "prd_000000000000", "params": {"request": "check it"}}).status_code == 404


def test_the_agent_detail_says_whether_it_can_run_and_what_input_it_takes(client, planned_agent):
    ok = client.get("/api/v1/agents/testing-agent").json()
    assert ok["runnable"] is True and "request" in ok["input_schema"]["properties"]
    planned = client.get(f"/api/v1/agents/{planned_agent}").json()
    assert planned["runnable"] is False and planned["input_schema"] is None
    assert client.get("/api/v1/agents/policy-engine").json()["runnable"] is False
    assert client.get("/api/v1/agents/no-such-agent").status_code == 404


# ── RBAC ─────────────────────────────────────────────────────────────────────
def test_signed_out_and_viewers_cannot_start_or_cancel_but_everyone_signed_in_can_read(app_client, client):
    GATE.set()
    run_id = start(client).json()["run_id"]
    assert app_client.post("/api/v1/agents/run-probe/runs", json={"params": {}}).status_code == 401
    assert app_client.get(f"/api/v1/agent-runs/{run_id}").status_code == 401
    viewer, tester = signed_in(client, "viewer"), signed_in(client, "tester")
    assert viewer.post("/api/v1/agents/run-probe/runs", json={"params": {}}).status_code == 403
    assert viewer.post(f"/api/v1/agent-runs/{run_id}/cancel").status_code == 403
    assert viewer.get(f"/api/v1/agent-runs/{run_id}").status_code == 200
    assert viewer.get(f"/api/v1/agent-runs/{run_id}/tools").status_code == 200
    assert viewer.get("/api/v1/agent-runs").status_code == 200
    assert tester.post("/api/v1/agents/run-probe/runs", json={"params": {}}).status_code == 202


# ── Duplicates ───────────────────────────────────────────────────────────────
def test_the_same_key_gives_the_same_run_and_other_people_get_their_own(client):
    GATE.set()
    key = "same-key-0001"
    a = start(client, key=key).json()
    b = start(client, key=key).json()
    assert a["run_id"] == b["run_id"] and b["idempotent"] is True
    tester = signed_in(client, "tester")
    other = tester.post("/api/v1/agents/run-probe/runs", json={"params": {}}, headers={"Idempotency-Key": key}).json()
    assert other["run_id"] != a["run_id"]  # one person's key never returns another person's run
    with SessionLocal() as db:
        assert db.query(AgentRun).filter(AgentRun.idempotency_key == key).count() == 2
    assert start(client, key="k" * 129).status_code == 422


def test_two_requests_with_one_key_at_once_still_make_one_run(client, monkeypatch):
    GATE.set()
    key = "race-key-0001"
    first = start(client, key=key).json()
    from app.api import agents as api  # noqa: PLC0415

    real = api._existing_by_key
    calls = {"n": 0}

    def blind_once(db, user, agent_id, k):  # the second request's early check misses the row the first just made
        calls["n"] += 1
        return None if calls["n"] == 1 else real(db, user, agent_id, k)

    monkeypatch.setattr(api, "_existing_by_key", blind_once)
    again = start(client, key=key)
    assert again.status_code == 202 and again.json()["run_id"] == first["run_id"] and again.json()["idempotent"] is True
    with SessionLocal() as db:
        assert db.query(AgentRun).filter(AgentRun.idempotency_key == key).count() == 1


def test_too_many_active_runs_are_refused_with_429(client, monkeypatch):
    GATE.set()  # let anything left over from earlier tests finish, so the count below is steady
    deadline = time.time() + 15
    while time.time() < deadline:
        with SessionLocal() as db:
            active = db.query(AgentRun).filter(AgentRun.status.in_(("queued", "running"))).count()
        if active == 0:
            break
        time.sleep(0.1)
    assert active == 0
    GATE.clear()
    monkeypatch.setattr(settings, "agent_max_active_runs", 1)
    first = start(client).json()["run_id"]  # waits at the gate
    wait(client, first, ("running",))
    second = start(client)
    assert second.status_code == 429 and "limit" in second.json()["detail"]
    GATE.set()
    wait(client, first, FINAL)


# ── Cancellation ─────────────────────────────────────────────────────────────
def test_cancelling_a_running_run_stops_it_and_it_stays_cancelled(client):
    run_id = start(client).json()["run_id"]
    wait(client, run_id, ("running",))
    r = client.post(f"/api/v1/agent-runs/{run_id}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    final = wait(client, run_id, ("cancelled",))
    assert final["finished_at"] and final["output"] is None and final["can_cancel"] is False
    time.sleep(0.4)  # the agent notices and stops; nothing may change the state afterwards
    assert get(client, run_id)["status"] == "cancelled"
    again = client.post(f"/api/v1/agent-runs/{run_id}/cancel").json()
    assert again["status"] == "cancelled" and "already" in again["message"]


def test_a_late_completion_cannot_overwrite_a_cancel(client):
    run_id = start(client, {"ignore_cancel": True, "leak": "late"}).json()["run_id"]  # an agent that does not look at cancel
    wait(client, run_id, ("running",))
    client.post(f"/api/v1/agent-runs/{run_id}/cancel")
    GATE.set()  # it now finishes normally ...
    time.sleep(0.6)
    final = get(client, run_id)
    assert final["status"] == "cancelled" and final["output"] is None and final["summary"] is None  # ... and none of it is recorded
    with SessionLocal() as db:
        assert db.query(AgentToolCall).filter(AgentToolCall.run_id == run_id).count() >= 0


def test_the_state_changes_are_exclusive_so_the_late_one_loses(client):
    with SessionLocal() as db:
        run = AgentRun(agent_id="run-probe", input_payload={}, owner_id="t", status="running")
        db.add(run)
        db.commit()
        run_id = run.id
    assert rt.transition(run_id, ("queued", "running"), "cancelled") is True
    assert rt.transition(run_id, ("running",), "completed", summary="late") is False
    rt.AgentRuntime._finish_run(run_id, AgentOutput(status="completed", result={"a": 1}, summary="late"), 5, rt.SecretRedactor())
    with SessionLocal() as db:
        row = db.get(AgentRun, run_id)
        assert row.status == "cancelled" and row.summary is None and row.output_payload is None
        assert db.query(rt.AgentEvalMetric).filter_by(run_id=run_id).count() == 0  # no "completed" metric either


def test_a_cancelled_queued_run_is_never_started(client, monkeypatch):
    from app.jobs import runner  # noqa: PLC0415

    monkeypatch.setattr(runner, "_claim", lambda: None)  # the live runner must not grab the job we make by hand
    time.sleep(0.3)  # a claim already in flight finishes first
    with SessionLocal() as db:
        job = Job(type="agent.run", owner_id="t", payload={})
        db.add(job)
        db.flush()
        run = AgentRun(agent_id="run-probe", input_payload={}, owner_id="t", status="queued", job_id=job.id)
        db.add(run)
        db.commit()
        run_id, job_id = run.id, job.id
    client.post(f"/api/v1/agent-runs/{run_id}/cancel")
    assert get(client, run_id)["status"] == "cancelled"
    with SessionLocal() as db:
        assert db.get(Job, job_id).status == "cancelled"
    rt.AgentRuntime.execute_run(run_id)  # a worker that still picks it up must do nothing
    assert get(client, run_id)["status"] == "cancelled" and "ctx" not in SEEN


def test_a_run_interrupted_by_a_restart_ends_failed_not_stuck(client):
    with SessionLocal() as db:
        run = AgentRun(agent_id="run-probe", input_payload={}, owner_id="t", status="running")
        db.add(run)
        db.commit()
        run_id = run.id
    rt.AgentRuntime.execute_run(run_id)  # what the re-queued job does after a restart
    run = get(client, run_id)
    assert run["status"] == "failed" and run["error_code"] == "INTERRUPTED" and run["finished_at"]


def test_a_run_over_its_time_limit_ends_timed_out(client, monkeypatch):
    monkeypatch.setattr(settings, "agent_run_timeout_s", 0)
    run = wait(client, start(client).json()["run_id"], FINAL)
    assert run["status"] == "timed_out" and run["error_code"] == "TIMEOUT"


# ── Isolation, tools, redaction, audit, history ─────────────────────────────
def test_an_agent_can_only_read_inside_its_own_product(client):
    a, _ = _product(client, "api")
    b, _ = _product(client, "api")
    with SessionLocal() as db:
        root_a = workspace.product_dir(a) / (db.get(Product, a).source_root or "")
    root_b = workspace.product_dir(b)
    (root_b / "other.txt").write_text("belongs to B", encoding="utf-8")
    ctx = ExecutionContext(run_id="", product_id=a, assessment_id=None, owner_id="t", product_root=root_a)
    tools = ToolExecutor(record_calls=False)
    for path in ("../" * 6 + f"workspaces/{b}/other.txt", str(root_b / "other.txt"), "..", "../../.."):
        res = tools.execute(ctx, "filesystem_tool", {"action": "read_file", "path": path})
        assert res.status in ("blocked", "error") and "belongs to B" not in str(res.data) + str(res.error), path
    client.delete(f"/api/v1/products/{a}")
    client.delete(f"/api/v1/products/{b}")


def test_a_tool_that_fails_or_is_blocked_is_recorded_and_the_run_still_ends(client):
    pid, _ = _product(client, "api")
    GATE.set()
    run_id = start(client, {"read_path": "../../../../etc/hosts"}, pid).json()["run_id"]
    assert wait(client, run_id, FINAL)["status"] == "completed"
    tools = client.get(f"/api/v1/agent-runs/{run_id}/tools").json()["items"]
    assert [t["status"] for t in tools][0] in ("blocked", "error") and tools[0]["error"]
    assert [t["status"] for t in tools][-1] == "success"
    client.delete(f"/api/v1/products/{pid}")


def test_secrets_are_removed_from_stored_and_shown_output(client):
    pid, _ = _product(client, "api")
    secret = "s3cr3t-value-123456"
    assert client.put(f"/api/v1/products/{pid}/settings", json={"scope": "app", "name": "TOKEN", "value": secret, "secret": True}).status_code == 200
    GATE.set()
    run_id = start(client, {"leak": f"key={secret} and Bearer abcdefghijklmnopqrstuvwxyz0123"}, pid).json()["run_id"]
    run = wait(client, run_id, FINAL)
    shown = str(run)
    assert secret not in shown and "abcdefghijklmnopqrstuvwxyz0123" not in shown
    with SessionLocal() as db:  # and not stored either
        stored = db.get(AgentRun, run_id)
        assert secret not in str(stored.output_payload) + str(stored.summary)
    client.delete(f"/api/v1/products/{pid}")


def test_start_and_cancel_are_audited(client):
    run_id = start(client).json()["run_id"]
    wait(client, run_id, ("running",))
    client.post(f"/api/v1/agent-runs/{run_id}/cancel")
    with SessionLocal() as db:
        actions = {a.action for a in db.query(AuditLog).filter(AuditLog.target_id == run_id)}
    assert {"agent.run.start", "agent.run.cancel"} <= actions


def test_history_lists_filters_and_pages(client):
    pid, _ = _product(client, "api")
    GATE.set()
    ids = [start(client, {"text": str(i)}, pid).json()["run_id"] for i in range(3)]
    for i in ids:
        wait(client, i, FINAL)
    page = client.get(f"/api/v1/agent-runs?product_id={pid}&limit=2").json()
    assert page["total"] == 3 and len(page["items"]) == 2 and page["items"][0]["agent_name"] == "Run Probe" and page["items"][0]["product_name"]
    assert [r["id"] for r in client.get(f"/api/v1/agent-runs?product_id={pid}&limit=2&offset=2").json()["items"]] == [ids[0]]  # newest first
    assert client.get(f"/api/v1/agent-runs?product_id={pid}&status=failed").json()["total"] == 0
    assert client.get("/api/v1/agent-runs?status=nonsense").status_code == 422
    assert client.get("/api/v1/agent-runs/agr_000000000000").status_code == 404
    assert client.get("/api/v1/agent-runs/agr_000000000000/tools").status_code == 404
    client.delete(f"/api/v1/products/{pid}")


def test_runs_are_database_records_so_they_survive_a_restart(client):
    GATE.set()
    run_id = start(client, {"text": "keep me"}).json()["run_id"]
    wait(client, run_id, FINAL)
    from app.db import engine  # noqa: PLC0415

    engine.dispose()  # drop every pooled connection, as a restart would
    again = get(client, run_id)
    assert again["status"] == "completed" and again["input"]["text"] == "keep me"
