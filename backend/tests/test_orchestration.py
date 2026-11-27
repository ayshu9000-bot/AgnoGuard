"""Workflow orchestration — Phase 2: validated state and deterministic, non-executing evaluation.

Shadow mode must never create TestRuns, AgentRuns, approvals or reports — only read state and
record what the graph decided.
"""

import pytest
from pydantic import ValidationError

from .conftest import SAMPLE_APP, make_zip, signed_in, wait_ready
from .test_workflows import _product, _insert_run


def _opt_in(client, aid: str, engine: str) -> None:
    from app.db import SessionLocal
    from app.models import Assessment

    with SessionLocal() as db:
        a = db.get(Assessment, aid)
        a.workflow_engine = engine
        db.commit()


def _counts() -> dict[str, int]:
    from sqlalchemy import func, select

    from app.db import SessionLocal
    from app.models import AgentRun, AgentWorkflowRun, TestResult, TestRun, WorkflowApproval

    with SessionLocal() as db:
        return {
            "test_runs": db.scalar(select(func.count(TestRun.id))) or 0,
            "test_results": db.scalar(select(func.count(TestResult.id))) or 0,
            "agent_runs": db.scalar(select(func.count(AgentRun.id))) or 0,
            "approvals": db.scalar(select(func.count(WorkflowApproval.id))) or 0,
            "workflow_runs": db.scalar(select(func.count(AgentWorkflowRun.id))) or 0,
        }


# ── State schema ─────────────────────────────────────────────────────────────
def test_state_rejects_unknown_fields_and_secret_shaped_payloads():
    from app.orchestration.state import WorkflowState

    with pytest.raises(ValidationError):
        WorkflowState(workflow_run_id="w", assessment_id="a", product_id="p", owner_id="u", smuggled="x")
    # Secrets never belong in graph state — a state with a credential field is rejected.
    with pytest.raises(ValidationError):
        WorkflowState(workflow_run_id="w", assessment_id="a", product_id="p", owner_id="u", api_key="sk-123")


def test_state_defaults_to_shadow_and_plan_phase():
    from app.orchestration.state import WorkflowState

    s = WorkflowState(workflow_run_id="w", assessment_id="a", product_id="p", owner_id="u")
    assert s.mode == "shadow" and s.phase == "plan" and s.pending is None


# ── Non-executing evaluation ─────────────────────────────────────────────────
def test_shadow_evaluation_computes_the_same_verdict_policy_would(client):
    pid, aid = _product(client, "api")
    _opt_in(client, aid, "shadow")
    _insert_run(aid, pid, "api", "completed", [("passed", None), ("failed", "critical")])

    from app.db import SessionLocal
    from app.models import AgentWorkflowRun
    from app.orchestration import service

    with SessionLocal() as db:
        run = service.start(db, aid, "test-user")
        assert run.mode == "shadow" and run.status == "queued"
        run_id = run.id

    out = service.evaluate(run_id)
    assert out["status"] == "completed" and out["phase"] == "done"

    with SessionLocal() as db:
        run = db.get(AgentWorkflowRun, run_id)
        summary = run.state_summary or {}
        # A critical failure must read fail — identical to what policy.decide produces.
        assert summary["preview_verdict"] == "fail"
        # Reasons follow the format "API test failed: 1 finding at critical or above."
        assert any("failed" in r and "finding" in r for r in summary["preview_reasons"])
        api = summary["check_states"]["api"]
        assert api["outcome"] == "not-passed" and api["run_id"]


def test_shadow_evaluation_creates_no_side_effects(client):
    pid, aid = _product(client, "api")
    _opt_in(client, aid, "shadow")
    before = _counts()

    from app.db import SessionLocal
    from app.orchestration import service

    with SessionLocal() as db:
        run = service.start(db, aid, "test-user")
        run_id = run.id
    service.evaluate(run_id)

    after = _counts()
    # The only row allowed to appear is the workflow run itself.
    assert after["test_runs"] == before["test_runs"]
    assert after["test_results"] == before["test_results"]
    assert after["agent_runs"] == before["agent_runs"]
    assert after["approvals"] == before["approvals"]
    assert after["workflow_runs"] == before["workflow_runs"] + 1


def test_shadow_evaluation_with_no_runs_is_inconclusive_not_pass(client):
    pid, aid = _product(client, "api")
    _opt_in(client, aid, "shadow")

    from app.db import SessionLocal
    from app.orchestration import service

    with SessionLocal() as db:
        run = service.start(db, aid, "test-user")
        run_id = run.id
    service.evaluate(run_id)

    with SessionLocal() as db:
        from app.models import AgentWorkflowRun

        summary = db.get(AgentWorkflowRun, run_id).state_summary or {}
        assert summary["preview_verdict"] == "inconclusive"


def test_start_returns_the_existing_active_run(client):
    pid, aid = _product(client, "api")
    _opt_in(client, aid, "shadow")

    from app.db import SessionLocal
    from app.orchestration import service

    with SessionLocal() as db:
        first = service.start(db, aid, "u1")
        second = service.start(db, aid, "u2")
        assert second.id == first.id


def test_legacy_assessment_defaults_to_shadow_mode_not_langgraph(client):
    """workflow_engine='legacy' must never silently become a live langgraph run."""
    pid, aid = _product(client, "api")
    assert "legacy"  # default engine — no opt-in

    from app.db import SessionLocal
    from app.models import Assessment
    from app.orchestration import service

    with SessionLocal() as db:
        assert db.get(Assessment, aid).workflow_engine == "legacy"
        run = service.start(db, aid, "u")
        assert run.mode == "shadow"
