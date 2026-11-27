"""Workflow orchestration — Phase 7: integration, security, and edge cases."""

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


def test_approval_binding_detects_tampering(client):
    """Approval params_hash must match recomputed hash; tampering denies."""
    from app.db import SessionLocal
    from app.models import AgentWorkflowRun, WorkflowApproval
    from app.orchestration import approvals, service

    pid, aid = _product(client, "api")
    _opt_in(client, aid, "shadow")
    with SessionLocal() as db:
        run = service.start(db, aid, "test-user")
        run_id = run.id
        # Request approval.
        approval = approvals.request_approval(db, run_id, "run_check", {"capability": "api"}, "test-user")
        approval_id = approval.id

    # Tamper with subject in DB.
    with SessionLocal() as db:
        approval = db.get(WorkflowApproval, approval_id)
        approval.subject = {"capability": "performance"}  # change capability
        db.commit()

    # Decide should fail with binding mismatch.
    with SessionLocal() as db:
        with pytest.raises(ValueError, match="binding mismatch"):
            approvals.decide_approval(db, approval_id, "approved", "admin")
        approval = db.get(WorkflowApproval, approval_id)
        assert approval.decision == "denied"


def test_approval_expiry(client):
    """Expired approvals cannot be decided."""
    from datetime import UTC, datetime, timedelta

    from app.db import SessionLocal
    from app.models import AgentWorkflowRun, WorkflowApproval
    from app.orchestration import approvals, service

    pid, aid = _product(client, "api")
    _opt_in(client, aid, "shadow")
    with SessionLocal() as db:
        run = service.start(db, aid, "test-user")
        run_id = run.id
        approval = approvals.request_approval(db, run_id, "run_check", {"capability": "api"}, "test-user")
        approval_id = approval.id
        # Force expiry (naive for SQLite).
        approval.expires_at = (datetime.now(UTC) - timedelta(seconds=1)).replace(tzinfo=None)
        db.commit()

    with SessionLocal() as db:
        with pytest.raises(ValueError, match="expired"):
            approvals.decide_approval(db, approval_id, "approved", "admin")
        approval = db.get(WorkflowApproval, approval_id)
        assert approval.decision == "expired"


def test_approval_single_use(client):
    """An approval can only be decided once."""
    from app.db import SessionLocal
    from app.orchestration import approvals, service

    pid, aid = _product(client, "api")
    _opt_in(client, aid, "shadow")
    with SessionLocal() as db:
        run = service.start(db, aid, "test-user")
        run_id = run.id
        approval = approvals.request_approval(db, run_id, "run_check", {"capability": "api"}, "test-user")
        approval_id = approval.id

    with SessionLocal() as db:
        approvals.decide_approval(db, approval_id, "approved", "admin")

    with SessionLocal() as db:
        with pytest.raises(ValueError, match="already approved"):
            approvals.decide_approval(db, approval_id, "denied", "admin")


def test_reconcile_workflows_recovers_orphaned_runs(client):
    """Startup reconcile should re-enqueue or fail orphaned workflow runs."""
    from app.db import SessionLocal
    from app.models import AgentWorkflowRun
    from app.orchestration import service

    pid, aid = _product(client, "api")
    _opt_in(client, aid, "shadow")
    with SessionLocal() as db:
        run = service.start(db, aid, "test-user")
        run_id = run.id
        # Simulate crash: set status to running but no job.
        run = db.get(AgentWorkflowRun, run_id)
        run.status = "running"
        run.job_id = None
        db.commit()

    # Reconcile should re-enqueue or fail.
    with SessionLocal() as db:
        service.reconcile_workflows(db)
        run = db.get(AgentWorkflowRun, run_id)
        # Either re-queued or failed (depends on attempts).
        assert run.status in ("queued", "failed")


def test_shadow_mode_never_executes_even_with_approvals(client):
    """Shadow mode must not create TestRuns even when approvals exist."""
    from sqlalchemy import func, select

    from app.db import SessionLocal
    from app.models import TestRun
    from app.orchestration import approvals, service

    pid, aid = _product(client, "api")
    _opt_in(client, aid, "shadow")
    with SessionLocal() as db:
        before = db.scalar(select(func.count(TestRun.id))) or 0
        run = service.start(db, aid, "test-user")
        run_id = run.id
        # Request and approve.
        approval = approvals.request_approval(db, run_id, "run_check", {"capability": "api"}, "test-user")
        approvals.decide_approval(db, approval.id, "approved", "admin")
        service.evaluate(run_id)
        after = db.scalar(select(func.count(TestRun.id))) or 0
        assert after == before  # no TestRuns created


def test_governance_isolation_no_agent_verdict_path(client):
    """Only governance_node may write assessment.verdict; agents must not."""
    from app.db import SessionLocal
    from app.models import Assessment
    from app.orchestration import service

    pid, aid = _product(client, "api")
    _opt_in(client, aid, "shadow")
    _insert_run(aid, pid, "api", "completed", [("passed", None)])
    with SessionLocal() as db:
        run = service.start(db, aid, "test-user")
        run_id = run.id
        service.evaluate(run_id)
        assessment = db.get(Assessment, aid)
        # Shadow mode must not write verdict.
        assert assessment.verdict is None


def test_iteration_cap(client, monkeypatch):
    """Workflow must fail if iterations exceed limit."""
    from app.config import settings
    from app.db import SessionLocal
    from app.models import AgentWorkflowRun
    from app.orchestration import service

    pid, aid = _product(client, "api")
    _opt_in(client, aid, "shadow")
    monkeypatch.setattr(settings, "workflow_max_iterations", 0)
    with SessionLocal() as db:
        run = service.start(db, aid, "test-user")
        run_id = run.id
        # advance should fail due to iteration cap.
        service.advance(db, run_id)
        run = db.get(AgentWorkflowRun, run_id)
        assert run.status == "failed"
        assert "Max iterations" in (run.state_summary or {}).get("error", "")
