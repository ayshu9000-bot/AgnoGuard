"""Workflows: the order of an assessment's checks, which are on, and conditions. Only allowed
step fields; the same limits and approvals as a manual run; the verdict is untouched."""

import time

import pytest

from app import workflows
from app.config import settings
from app.workflows import WorkflowError, validate

from .conftest import SAMPLE_APP, make_zip, signed_in, wait_ready, wait_run

CHECKS = ["api", "performance", "security"]


def step(cap, **kw):
    return {"capability": cap, "enabled": True, "options": {}, "runIf": None, **kw}


# ── The rules ────────────────────────────────────────────────────────────────
def test_default_order_follows_the_fixed_order_and_the_checks():
    assert [s["capability"] for s in workflows.default_steps(["security", "ui", "api", "performance"])] == ["api", "ui", "performance", "security"]
    assert [s["capability"] for s in workflows.default_steps(["security"])] == ["security"]


def test_a_valid_workflow_is_kept_as_given():
    raw = [step("security"), step("api"), step("performance", runIf={"after": "api", "result": "passed"}, options={"users": 5})]
    out = validate(raw, CHECKS, ran=set())
    assert [s["capability"] for s in out] == ["security", "api", "performance"]
    assert out[2]["runIf"] == {"after": "api", "result": "passed"}
    assert out[2]["options"] == {"users": 5}  # only what was set: .env defaults still apply for the rest
    assert out[0]["options"] == {}


@pytest.mark.parametrize(
    "raw, message",
    [
        ([], "at least one"),
        ("api", "at least one"),
        ([step("api"), step("api"), step("security")], "once"),
        ([step("api"), step("security")], "missing Performance"),
        ([step("api"), step("performance"), step("security"), step("ui")], "not in this assessment: UI"),
        ([step("api"), step("performance"), {**step("security"), "command": "rm -rf /"}], "Step 3"),  # no other fields exist
        ([step("api"), step("performance"), {"capability": "shell", "enabled": True}], "Step 3"),
        ([step("performance", runIf={"after": "api", "result": "passed"}), step("api"), step("security")], "must point at a check above it"),
        ([step("api"), step("performance", runIf={"after": "performance", "result": "passed"}), step("security")], "must point at a check above it"),
        ([step("api", enabled=False), step("performance", runIf={"after": "api", "result": "passed"}), step("security")], "turned off"),
        ([step("api"), step("performance", options={"users": 500}), step("security")], "Performance"),  # hard limits stay
    ],
)
def test_bad_workflows_are_refused_with_a_plain_reason(raw, message):
    with pytest.raises(WorkflowError, match=message):
        validate(raw, CHECKS, ran=set())


def test_a_check_that_already_ran_cant_be_turned_off():
    with pytest.raises(WorkflowError, match="API already ran"):
        validate([step("api", enabled=False), step("performance"), step("security")], CHECKS, ran={"api"})
    validate([step("security", enabled=False), step("performance"), step("api")], CHECKS, ran={"api"})  # others can


def test_missing_default_options_never_break_the_assessment_view(monkeypatch):
    """Found by the autorun test: describing an assessment asks every step for its options."""
    from app.testing import service as testing

    monkeypatch.setattr(testing, "AUTO_OPTIONS", {"api": {"maxSeconds": 15}})  # nothing for the other checks
    assert testing.effective_options("ui", {}) == {}
    assert testing.effective_options("api", {"seed": 7}) == {"maxSeconds": 15, "seed": 7}
    assert all(workflows.needs_approval(c, {}) in (True, False) for c in workflows.CAPABILITIES)


def test_steps_that_need_approval_are_marked_manual():
    assert workflows.needs_approval("performance", {"users": 30}) is True  # above 20 users
    assert workflows.needs_approval("performance", {}) is False
    assert workflows.needs_approval("api", {"allowStateChanging": True}) is True
    assert workflows.needs_approval("api", {}) is False


# ── What happens next, from real runs ────────────────────────────────────────
def _product(client, checks: str, target: str | None = None) -> tuple[str, str]:
    pid = client.post(
        "/api/v1/products/zip",
        files={"file": ("p.zip", make_zip(SAMPLE_APP), "application/zip")},
        data={"name": "Workflow target", "checks": checks, "ownerEmail": "owner@example.com"},
    ).json()["id"]
    assert wait_ready(client, pid)["status"] == "ready"
    if target:
        assert client.put(f"/api/v1/products/{pid}/target", json={"url": target, "environment": "staging", "authorized": True}).status_code == 200
    return pid, client.get(f"/api/v1/products/{pid}").json()["assessment"]["id"]


def _insert_run(aid: str, pid: str, capability: str, status: str, results: list[tuple[str, str | None]]) -> str:
    from app.db import SessionLocal
    from app.models import TestResult, TestRun, utcnow

    with SessionLocal() as db:
        run = TestRun(product_id=pid, assessment_id=aid, capability=capability, status=status, target_url="http://x", owner_id="test", finished_at=utcnow())
        db.add(run)
        db.commit()
        for st, sev in results:
            db.add(TestResult(run_id=run.id, product_id=pid, assessment_id=aid, capability=capability, name="r", status=st, severity=sev))
        db.commit()
        return run.id


def _plan(aid: str) -> dict[str, tuple[str, str | None]]:
    from app.db import SessionLocal
    from app.models import Assessment

    with SessionLocal() as db:
        return {s["capability"]: (s["next"], s["reason"]) for s in workflows.plan(db, db.get(Assessment, aid))}


def test_conditions_wait_skip_or_go_by_the_earlier_checks_real_result(client):
    pid, aid = _product(client, "api,performance")
    raw = [step("api"), step("performance", runIf={"after": "api", "result": "passed"})]
    assert client.put(f"/api/v1/assessments/{aid}/workflow", json={"steps": raw}).status_code == 200
    assert _plan(aid)["performance"] == ("wait", "Waiting for API")  # API hasn't finished

    _insert_run(aid, pid, "api", "completed", [("passed", None), ("failed", "critical")])
    assert _plan(aid) == {"api": ("ran", None), "performance": ("skip", "Runs only if API passed")}
    body = client.get(f"/api/v1/products/{pid}").json()["assessment"]
    perf = next(c for c in body["checks"] if c["key"] == "performance")
    assert (perf["status"], perf["reason"]) == ("skipped", "Runs only if API passed")
    client.delete(f"/api/v1/products/{pid}")


def test_runs_only_if_the_earlier_check_did_not_pass(client):
    pid, aid = _product(client, "api,performance")
    raw = [step("api"), step("performance", runIf={"after": "api", "result": "not-passed"})]
    client.put(f"/api/v1/assessments/{aid}/workflow", json={"steps": raw})
    _insert_run(aid, pid, "api", "error", [])  # a tool error is "not passed", never a pass
    assert _plan(aid)["performance"] == ("go", None)
    client.delete(f"/api/v1/products/{pid}")


def test_a_check_that_passed_lets_the_next_one_go(client):
    pid, aid = _product(client, "api,performance")
    raw = [step("api"), step("performance", runIf={"after": "api", "result": "passed"})]
    client.put(f"/api/v1/assessments/{aid}/workflow", json={"steps": raw})
    _insert_run(aid, pid, "api", "completed", [("passed", None), ("failed", "low")])  # below the fail level
    assert _plan(aid)["performance"] == ("go", None)
    client.delete(f"/api/v1/products/{pid}")


# ── Through the API ──────────────────────────────────────────────────────────
def test_the_default_workflow_is_shown_and_saving_changes_the_product(client):
    pid, aid = _product(client, "api,performance,security")
    a = client.get(f"/api/v1/products/{pid}").json()["assessment"]
    assert [s["capability"] for s in a["workflow"]] == ["api", "performance", "security"]
    assert all(s["enabled"] and s["runIf"] is None and s["manual"] is False for s in a["workflow"])

    raw = [step("security"), step("api"), step("performance", enabled=False)]
    r = client.put(f"/api/v1/assessments/{aid}/workflow", json={"steps": raw})
    assert r.status_code == 200, r.text
    a = r.json()["assessment"]
    assert [(s["capability"], s["enabled"]) for s in a["workflow"]] == [("security", True), ("api", True), ("performance", False)]
    assert next(c for c in a["checks"] if c["key"] == "performance")["status"] == "skipped"

    r = client.delete(f"/api/v1/assessments/{aid}/workflow")  # back to the default
    assert [(s["capability"], s["enabled"]) for s in r.json()["assessment"]["workflow"]] == [("api", True), ("performance", True), ("security", True)]
    client.delete(f"/api/v1/products/{pid}")


def test_bad_input_is_refused_and_viewers_cant_change_anything(client):
    pid, aid = _product(client, "api,performance")
    r = client.put(f"/api/v1/assessments/{aid}/workflow", json={"steps": [step("api"), step("performance", options={"users": 500})]})
    assert r.status_code == 422 and "Performance" in r.json()["detail"]
    r = client.put(f"/api/v1/assessments/{aid}/workflow", json={"steps": [step("api")]})
    assert r.status_code == 422 and "missing Performance" in r.json()["detail"]
    viewer = signed_in(client, "viewer")
    assert viewer.put(f"/api/v1/assessments/{aid}/workflow", json={"steps": [step("api"), step("performance")]}).status_code == 403
    assert viewer.delete(f"/api/v1/assessments/{aid}/workflow").status_code == 403
    assert client.put("/api/v1/assessments/asm_000000000000/workflow", json={"steps": []}).status_code == 404
    client.delete(f"/api/v1/products/{pid}")


def test_a_finished_assessment_cant_be_changed(client):
    pid, aid = _product(client, "api,performance")
    assert client.post(f"/api/v1/assessments/{aid}/finish").status_code == 200
    r = client.put(f"/api/v1/assessments/{aid}/workflow", json={"steps": [step("api"), step("performance")]})
    assert r.status_code == 409
    client.delete(f"/api/v1/products/{pid}")


# ── A real run, end to end ───────────────────────────────────────────────────
def test_the_orchestrator_follows_the_workflow_and_a_report_follows(client, buggy_url, monkeypatch):
    """API first; performance only if the API passed. The buggy API fails, so performance is
    skipped (not run, not passed), and the report still comes: FAIL, with the skip listed."""
    from app.testing import service as testing

    monkeypatch.setattr(settings, "auto_run_checks", True)
    monkeypatch.setattr(settings, "auto_agent_workflow", False)  # the fixed-adapter autorun, not the agent workflow
    monkeypatch.setattr(settings, "auto_security_scan", False)
    monkeypatch.setattr(testing, "AUTO_OPTIONS", {**testing._auto_options(), "api": {"maxSeconds": 15, "seed": 7}})

    pid, aid = _product(client, "api,performance")
    raw = [step("api"), step("performance", runIf={"after": "api", "result": "passed"})]
    assert client.put(f"/api/v1/assessments/{aid}/workflow", json={"steps": raw}).status_code == 200
    # The live URL makes the app reachable: the workflow starts.
    assert client.put(f"/api/v1/products/{pid}/target", json={"url": buggy_url, "environment": "staging", "authorized": True}).status_code == 200

    deadline = time.time() + 120
    a = None
    while time.time() < deadline:
        a = client.get(f"/api/v1/products/{pid}").json()["assessment"]
        if a["report"] and a["report"]["status"] == "done":
            break
        time.sleep(0.5)
    assert a and a["report"]["status"] == "done", a
    states = {c["key"]: (c["status"], c["reason"]) for c in a["checks"]}
    assert states["api"][0] == "done" and states["performance"] == ("skipped", "Runs only if API passed")
    assert a["verdict"] == "fail"
    runs = client.get(f"/api/v1/products/{pid}/test-runs").json()["items"]
    assert [r["capability"] for r in runs] == ["api"]  # performance never ran
    page = client.get(f"/api/v1/reports/{a['report']['id']}/html").text  # the skip is in the report, with its reason
    assert "Not applicable" in page and "Runs only if API passed" in page
    client.delete(f"/api/v1/products/{pid}")
