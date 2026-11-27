"""Resume hooks: the bridge between AgnoGuard completion events and LangGraph jobs.

When an AgentRun, TestRun, or approval decision finishes, we enqueue a `workflow.resume` job
rather than resuming the graph inline. The job handler then calls `workflow.advance` with the
new state fragment. This gives crash recovery and idempotency: a duplicate resume job is a
no-op if the workflow has already moved on.
"""

import logging
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import jobs
from app.models import AgentRun, AgentWorkflowRun, TestRun, WorkflowApproval

log = logging.getLogger(__name__)


def _maybe_enqueue_resume(db: Session, workflow_run_id: str, kind: str, ref: str) -> None:
    """Enqueue a resume job only if the workflow is still waiting on this exact ref.
    Idempotent: the job handler checks awaiting on claim."""
    run = db.get(AgentWorkflowRun, workflow_run_id)
    if run is None or run.status in ("completed", "failed", "cancelled"):
        return
    if run.awaiting != kind or run.awaiting_ref != ref:
        # Already moved on — ignore.
        return
    jobs.enqueue(db, "workflow.resume", run.owner_id, run.product_id, {"workflow_run_id": workflow_run_id, "kind": kind, "ref": ref})


def on_agent_run_finished_safely(db: Session, run: AgentRun) -> None:
    """Hook called by AgentRuntime when an agent run finishes. If it was part of a workflow,
    enqueue a resume job."""
    if run.assessment_id is None:
        return
    workflows = db.scalars(
        select(AgentWorkflowRun).where(AgentWorkflowRun.assessment_id == run.assessment_id, AgentWorkflowRun.status.in_(("running", "paused")))
    ).all()
    for wf in workflows:
        _maybe_enqueue_resume(db, wf.id, "agent_run", run.id)


def on_test_run_finished_safely(db: Session, run: TestRun) -> None:
    """Hook called by testing/service when a test run finishes. If the assessment has an active
    workflow, enqueue a resume job."""
    if run.assessment_id is None:
        return
    workflows = db.scalars(
        select(AgentWorkflowRun).where(AgentWorkflowRun.assessment_id == run.assessment_id, AgentWorkflowRun.status.in_(("running", "paused")))
    ).all()
    for wf in workflows:
        _maybe_enqueue_resume(db, wf.id, "test_run", run.id)


def on_approval_decided_safely(db: Session, approval: WorkflowApproval) -> None:
    """Hook called by approvals.decide_approval. If the workflow is waiting on this approval,
    enqueue a resume job."""
    if approval.decision != "approved":
        return
    run = db.get(AgentWorkflowRun, approval.workflow_run_id)
    if run is None or run.status in ("completed", "failed", "cancelled"):
        return
    if run.awaiting != "approval" or run.awaiting_ref != approval.id:
        return
    _maybe_enqueue_resume(db, run.id, "approval", approval.id)
