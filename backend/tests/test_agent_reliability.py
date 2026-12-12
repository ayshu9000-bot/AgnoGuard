"""Agent platform reliability: invalid AI output fails (never invented), runs always end, nothing is
overwritten, recovery and isolation hold. A scripted model stands in for the external AI only."""

import json
import os
import subprocess
import time
from datetime import UTC, datetime, timedelta

import pytest

from app import ai_settings, workspace
from app.agent_platform import runtime as rt
from app.agent_platform.context import ExecutionContext
from app.agent_platform.models.base import ModelResponse
from app.agent_platform.tools.executor import ToolExecutor
from app.db import SessionLocal
from app.jobs import runner
from app.models import AgentRun, Job, Product

from .test_workflows import _product

FINAL = ("completed", "failed", "cancelled", "timed_out")
VALID = {"summary": "Check the API and scan the code.", "items": [{"capability": "api", "title": "API check", "why": "A spec exists"}], "not_planned": []}


class ScriptedModel:
    """What the external AI would send back. The test decides the text; the agent and runtime are real."""

    provider_name = "scripted"
    reply = ""

    def generate(self, model, messages, temperature=0.0, max_tokens=2048, timeout_s=60.0, tools=None):
        return ModelResponse(content=ScriptedModel.reply, model=model, provider="scripted", prompt_tokens=11, completion_tokens=7, total_cost_usd=0.0001)


@pytest.fixture
def scripted(monkeypatch):
    monkeypatch.setattr(rt.ModelProviderFactory, "get_provider", staticmethod(lambda provider_name=None, api_key=None: ScriptedModel()))
    return ScriptedModel


def run_plan(client, product_id, request="Check the API", params=None):
    r = client.post("/api/v1/agents/testing-agent/runs", json={"product_id": product_id, "params": {"request": request, **(params or {})}})
    assert r.status_code == 202, r.text
    run_id = r.json()["run_id"]
    deadline = time.time() + 15
    while time.time() < deadline:
        run = client.get(f"/api/v1/agent-runs/{run_id}").json()
        if run["status"] in FINAL:
            return run
        time.sleep(0.05)
    raise AssertionError("run did not finish")


# ── Invalid AI output is a failure, never a made-up plan ─────────────────────
def test_a_valid_plan_completes(client, scripted):
    pid, _ = _product(client, "api")
    scripted.reply = json.dumps(VALID)
    run = run_plan(client, pid)
    assert run["status"] == "completed" and run["output"]["items"][0]["capability"] == "api" and run["error"] is None
    client.delete(f"/api/v1/products/{pid}")


def test_a_markdown_fence_around_a_valid_plan_is_only_formatting(client, scripted):
    pid, _ = _product(client, "api")
    scripted.reply = "```json\n" + json.dumps(VALID) + "\n```"
    assert run_plan(client, pid)["status"] == "completed"
    client.delete(f"/api/v1/products/{pid}")


def test_a_plan_with_only_reasons_for_planning_nothing_is_valid(client, scripted):
    pid, _ = _product(client, "api")
    scripted.reply = json.dumps({"summary": "Nothing can run.", "items": [], "not_planned": [{"what": "UI", "why": "No web interface"}]})
    run = run_plan(client, pid)
    assert run["status"] == "completed" and run["output"]["items"] == []
    client.delete(f"/api/v1/products/{pid}")


BAD = {
    "not json at all": ("(reply)", "Not valid JSON"),
    "": ("(reply)", "Not valid JSON"),
    "[1, 2]": ("(reply)", "Expected a JSON object"),
    "null": ("(reply)", "Expected a JSON object"),
    json.dumps({"items": VALID["items"]}): ("summary", "required"),
    json.dumps({**VALID, "summary": ""}): ("summary", ""),
    json.dumps({**VALID, "items": [{**VALID["items"][0], "capability": "hack-the-planet"}]}): ("items.0.capability", ""),
    json.dumps({**VALID, "items": [{"capability": "api", "title": "t"}]}): ("items.0.why", "required"),
    json.dumps({"summary": "x", "items": [], "not_planned": []}): ("(reply)", "at least one item"),
    json.dumps({**VALID, "surprise": 1}): ("surprise", ""),
    json.dumps({**VALID, "items": "api"}): ("items", ""),
    json.dumps({**VALID, "items": [{**VALID["items"][0], "extra": True}]}): ("items.0.extra", ""),
}


@pytest.mark.parametrize("reply", list(BAD))
def test_invalid_or_incomplete_model_output_fails_the_run_and_is_never_replaced(client, scripted, reply):
    pid, _ = _product(client, "api")
    scripted.reply = reply
    run = run_plan(client, pid)
    field, fragment = BAD[reply]
    assert run["status"] == "failed", run  # never "completed"
    assert run["error_code"] == "AI_OUTPUT_INVALID" and run["error"].startswith("The model's reply is not a valid test plan")
    problems = run["output"]["validation_errors"]
    assert problems and any(p["field"] == field and fragment.lower() in p["message"].lower() for p in problems), problems
    assert run["output"]["raw_reply"] == reply.strip()  # the original reply is kept for the owner to read
    assert "items" not in run["output"] or run["output"].get("items") in (None, [])  # no plan was made up
    assert "Synthesized" not in json.dumps(run)
    client.delete(f"/api/v1/products/{pid}")


def test_a_plan_with_more_items_than_asked_for_is_refused(client, scripted):
    pid, _ = _product(client, "api")
    scripted.reply = json.dumps({**VALID, "items": [VALID["items"][0]] * 3})
    run = run_plan(client, pid, params={"max_items": 2})
    assert run["status"] == "failed" and run["error_code"] == "AI_OUTPUT_INVALID" and "More than the 2 items" in run["error"]
    client.delete(f"/api/v1/products/{pid}")


def test_invalid_output_is_recorded_in_history_with_its_cost(client, scripted):
    pid, _ = _product(client, "api")
    scripted.reply = "nope"
    run = run_plan(client, pid)
    row = next(r for r in client.get(f"/api/v1/agent-runs?product_id={pid}&status=failed").json()["items"] if r["id"] == run["id"])
    assert row["error_code"] == "AI_OUTPUT_INVALID" and row["finished_at"] and row["duration_ms"] is not None
    assert (run["prompt_tokens"], run["completion_tokens"]) == (11, 7)  # the call was made and paid for; it is shown
    client.delete(f"/api/v1/products/{pid}")


def test_a_secret_in_a_bad_reply_is_scrubbed_from_what_is_kept(client, scripted):
    pid, _ = _product(client, "api")
    scripted.reply = "here you go: Bearer abcdefghijklmnopqrstuvwxyz0123456789"
    run = run_plan(client, pid)
    assert "abcdefghijklmnopqrstuvwxyz0123456789" not in json.dumps(run)
    with SessionLocal() as db:
        assert "abcdefghijklmnopqrstuvwxyz0123456789" not in str(db.get(AgentRun, run["id"]).output_payload)
    client.delete(f"/api/v1/products/{pid}")


def test_a_provider_failure_is_a_failed_run_with_an_identifying_code(client, monkeypatch):
    pid, _ = _product(client, "api")
    monkeypatch.setattr(ai_settings, "get_api_key", lambda: None)  # the real provider, with no key
    run = run_plan(client, pid)
    assert run["status"] == "failed" and run["error_code"] == "MODEL_AUTH" and "key" in run["error"].lower()
    client.delete(f"/api/v1/products/{pid}")


# ── A finished run is a real plan ────────────────────────────────────────────
def _plans(client, pid):
    deadline = time.time() + 10  # the plan is written just after the run's final state
    while True:
        plans = client.get(f"/api/v1/products/{pid}/plans").json()["items"]
        if plans or time.time() > deadline:
            return plans
        time.sleep(0.1)


def test_a_completed_run_becomes_a_plan_the_owner_can_approve_and_run(client, scripted):
    pid, _ = _product(client, "api")
    scripted.reply = json.dumps(VALID)
    run = run_plan(client, pid, request="Check the API please")
    assert run["status"] == "completed"
    plan = _plans(client, pid)[0]
    assert plan["request"] == "Check the API please" and plan["status"] == "ready" and plan["summary"] == VALID["summary"]
    assert [i["capability"] for i in plan["items"]] == ["api"]
    assert plan["items"][0]["options"] and plan["items"][0]["needsApproval"] is False  # the checked settings, not the raw reply
    detail = client.get(f"/api/v1/plans/{plan['id']}").json()
    assert detail["status"] == "ready"
    client.delete(f"/api/v1/products/{pid}")


def test_a_run_that_planned_nothing_leaves_a_failed_plan_with_the_reason(client, scripted):
    pid, _ = _product(client, "api")
    scripted.reply = json.dumps({"summary": "Nothing can run.", "items": [], "not_planned": [{"what": "UI", "why": "No web interface"}]})
    run = run_plan(client, pid)
    assert run["status"] == "completed"
    plan = _plans(client, pid)[0]
    assert plan["status"] == "failed" and "None of AgnoGuard's checks fit" in plan["error"]
    assert plan["notPlanned"] == [{"what": "UI", "why": "No web interface"}]
    client.delete(f"/api/v1/products/{pid}")


def test_a_failed_run_makes_no_plan(client, scripted):
    pid, _ = _product(client, "api")
    scripted.reply = "not json"
    run = run_plan(client, pid)
    assert run["status"] == "failed"
    assert _plans(client, pid) == []
    client.delete(f"/api/v1/products/{pid}")


# ── A run always ends ────────────────────────────────────────────────────────
def test_an_error_while_setting_a_run_up_ends_it_failed_not_stuck_running(client, scripted, monkeypatch):
    pid, _ = _product(client, "api")
    monkeypatch.setattr(rt, "effective", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("settings broke, token Bearer abcdefghijklmnopqrstuvwxyz0123456789")))
    run = run_plan(client, pid)
    assert run["status"] == "failed" and run["error_code"] == "SETUP_ERROR" and run["finished_at"]
    assert "abcdefghijklmnopqrstuvwxyz0123456789" not in json.dumps(run)
    client.delete(f"/api/v1/products/{pid}")


def _running_run(status="running"):
    with SessionLocal() as db:
        run = AgentRun(agent_id="testing-agent", input_payload={}, owner_id="t", status=status)
        db.add(run)
        db.commit()
        return run.id


def _row(run_id):
    with SessionLocal() as db:
        return db.get(AgentRun, run_id)


def test_a_late_completion_cannot_overwrite_a_timeout():
    run_id = _running_run()
    assert rt.transition(run_id, ("running",), "timed_out", error_code="TIMEOUT") is True
    rt.AgentRuntime._finish_run(run_id, rt.AgentOutput(status="completed", result={"a": 1}, summary="late"), 5, rt.SecretRedactor())
    row = _row(run_id)
    assert row.status == "timed_out" and row.summary is None and row.output_payload is None and row.error_code == "TIMEOUT"


def test_a_run_that_finishes_after_its_time_limit_is_timed_out_not_completed():
    run_id = _running_run()
    rt.AgentRuntime._finish_run(run_id, rt.AgentOutput(status="completed", result={"a": 1}), 5, rt.SecretRedactor(), over_time=True)
    assert _row(run_id).status == "timed_out"


def test_nothing_leaves_a_final_state():
    for final in FINAL:
        run_id = _running_run()
        assert rt.transition(run_id, ("queued", "running"), final)
        for target in ("running", "completed", "failed", "cancelled", "timed_out"):
            assert rt.transition(run_id, ("queued", "running"), target) is False
        assert _row(run_id).status == final


# ── Restart recovery ─────────────────────────────────────────────────────────
def _quiet():
    deadline = time.time() + 15
    while time.time() < deadline:
        with SessionLocal() as db:
            if db.query(Job).filter(Job.status.in_(("queued", "running"))).count() == 0:
                return
        time.sleep(0.1)
    raise AssertionError("the queue did not settle")


def _job(status, attempts=0, payload=None):
    with SessionLocal() as db:
        job = Job(type="agent.run", owner_id="t", payload=payload or {}, status=status, attempts=attempts)
        db.add(job)
        db.commit()
        return job.id


def _run_with_job(job_id, status="running", age_s=0):
    with SessionLocal() as db:
        run = AgentRun(agent_id="testing-agent", input_payload={}, owner_id="t", status=status, job_id=job_id)
        run.created_at = datetime.now(UTC) - timedelta(seconds=age_s)
        db.add(run)
        db.commit()
        return run.id


def test_startup_reconciles_runs_whose_job_is_over_and_leaves_the_rest():
    _quiet()
    rt.reconcile_runs()  # the database is shared by the session: settle runs other tests left behind first
    ended = _run_with_job(_job("failed"))  # the job gave up (too many restarts): this run can never finish
    lost = _run_with_job(None, "queued", age_s=300)  # never got a job
    fresh = _run_with_job(None, "queued", age_s=1)  # being created right now
    waiting = _run_with_job(_job("queued"), "queued")  # its job will still run
    working = _run_with_job(_job("running"), "running")  # its job is running
    done = _run_with_job(_job("succeeded"), "completed")  # already final
    assert rt.reconcile_runs() == 2
    assert (_row(ended).status, _row(ended).error_code) == ("failed", "ORPHANED") and _row(ended).finished_at
    assert (_row(lost).status, _row(lost).error_code) == ("failed", "ORPHANED")
    assert [_row(i).status for i in (fresh, waiting, working, done)] == ["queued", "queued", "running", "completed"]
    for i in (fresh, waiting, working, done, ended, lost):
        with SessionLocal() as db:
            db.delete(db.get(AgentRun, i))
            db.commit()
    with SessionLocal() as db:
        db.query(Job).filter(Job.owner_id == "t", Job.type == "agent.run").delete()
        db.commit()


def test_the_real_restart_recovery_requeues_the_job_and_the_run_ends_interrupted():
    _quiet()
    run_id = _run_with_job(None, "running")
    job_id = _job("running", attempts=1, payload={"run_id": run_id, "agent_id": "testing-agent"})  # a worker was killed mid-run
    with SessionLocal() as db:
        db.get(AgentRun, run_id).job_id = job_id
        db.commit()
    runner._recover()  # what the application does when it starts
    with SessionLocal() as db:
        assert db.get(Job, job_id).status == "queued"  # it will be picked up again
    deadline = time.time() + 15
    while time.time() < deadline and _row(run_id).status == "running":
        time.sleep(0.1)  # the re-queued job runs the handler for real
    row = _row(run_id)
    assert (row.status, row.error_code) == ("failed", "INTERRUPTED") and row.finished_at
    with SessionLocal() as db:
        db.delete(db.get(AgentRun, run_id))
        db.commit()


def test_a_job_that_was_interrupted_too_many_times_leaves_no_run_stuck():
    _quiet()
    job_id = _job("running", attempts=3)
    run_id = _run_with_job(job_id, "running")
    runner._recover()  # the job is failed ("interrupted too many times") ...
    with SessionLocal() as db:
        assert db.get(Job, job_id).status == "failed"
    assert _row(run_id).status == "running"  # ... and the run would be stuck, until startup reconciles it
    rt.reconcile_runs()
    assert (_row(run_id).status, _row(run_id).error_code) == ("failed", "ORPHANED")
    with SessionLocal() as db:
        db.delete(db.get(AgentRun, run_id))
        db.commit()


# ── Product isolation for every tool call ────────────────────────────────────
ACTIONS = ("read_file", "list_dir")


@pytest.mark.parametrize("action", ACTIONS)
def test_every_tool_action_stays_inside_its_own_product(client, action):
    a, _ = _product(client, "api")
    b, _ = _product(client, "api")
    with SessionLocal() as db:
        root_a = workspace.product_dir(a) / (db.get(Product, a).source_root or "")
    root_b = workspace.product_dir(b)
    (root_b / "other.txt").write_text("belongs to B", encoding="utf-8")
    ctx = ExecutionContext(run_id="", product_id=a, assessment_id=None, owner_id="t", product_root=root_a)
    tools = ToolExecutor(record_calls=False)
    for path in (str(root_b / "other.txt"), str(root_b), "..", "../..", "../../..", "..\\..", f"../{b}", "/etc/hosts", "C:\\Windows\\win.ini", "~"):
        res = tools.execute(ctx, "filesystem_tool", {"action": action, "path": path})
        leaked = "belongs to B" in str(res.data) + str(res.error) or "other.txt" in str(res.data)
        assert not leaked, (action, path)
        assert res.status in ("blocked", "error"), (action, path, res.status)
    nothing = ExecutionContext(run_id="", product_id=None, assessment_id=None, owner_id="t", product_root=None)
    assert tools.execute(nothing, "filesystem_tool", {"action": action, "path": ""}).status == "error"  # no product, no files
    client.delete(f"/api/v1/products/{a}")
    client.delete(f"/api/v1/products/{b}")


def test_a_link_inside_a_product_cannot_lead_out_of_it(client, tmp_path):
    pid, _ = _product(client, "api")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside the product", encoding="utf-8")
    with SessionLocal() as db:
        root = workspace.product_dir(pid) / (db.get(Product, pid).source_root or "")
    link = root / "escape"
    try:
        os.symlink(outside, link)  # a link to a file
        target = "escape"
    except (OSError, NotImplementedError):  # Windows without link rights: a directory junction needs none
        folder = tmp_path / "outside_dir"
        folder.mkdir()
        (folder / "outside.txt").write_text("outside the product", encoding="utf-8")
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(folder)], capture_output=True, text=True)
        if made.returncode != 0:
            pytest.skip("cannot create a link or junction here")
        target = "escape/outside.txt"
    ctx = ExecutionContext(run_id="", product_id=pid, assessment_id=None, owner_id="t", product_root=root)
    tools = ToolExecutor(record_calls=False)
    assert (root / "escape").exists()  # the link really is there
    for action in ACTIONS:
        res = tools.execute(ctx, "filesystem_tool", {"action": action, "path": target if action == "read_file" else "escape"})
        assert res.status in ("blocked", "error") and "outside the product" not in str(res.data) + str(res.error), action
    client.delete(f"/api/v1/products/{pid}")
