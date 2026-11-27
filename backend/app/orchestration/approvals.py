"""Workflow approvals: request, decide, and audit. Bound to exact action + subject + params.
Single use, expires, replay-protected. Fail closed: denied/expired/mismatch -> action blocked."""

import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import audit
from app.config import settings as app_settings
from app.models import AgentWorkflowRun, WorkflowApproval, WorkflowApprovalEvent, utcnow

log = logging.getLogger(__name__)


def _ensure_aware(dt: datetime) -> datetime:
    """SQLite returns naive datetimes; make them UTC-aware for comparison."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def _canonical_json(obj: Any) -> str:
    """Deterministic JSON for hashing: sorted keys, no whitespace."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def compute_params_hash(action: str, subject: dict[str, Any], assessment_id: str, product_id: str, expires_at: datetime) -> str:
    """SHA-256 over the exact binding: action + subject + assessment + product + expiry."""
    # Normalize expires_at to naive for consistent hashing (SQLite stores naive).
    expires_at_naive = expires_at.replace(tzinfo=None) if expires_at.tzinfo else expires_at
    payload = {
        "action": action,
        "subject": subject,
        "assessment_id": assessment_id,
        "product_id": product_id,
        "expires_at": expires_at_naive.isoformat(),
    }
    return hashlib.sha256(_canonical_json(payload).encode()).hexdigest()


def request_approval(db: Session, run_id: str, action: str, subject: dict[str, Any], actor_id: str) -> WorkflowApproval:
    """Create a pending approval request. Idempotent: same action+subject+hash returns existing."""
    run = db.get(AgentWorkflowRun, run_id)
    if run is None:
        raise LookupError("Workflow run not found")
    expires_at = datetime.now(UTC) + timedelta(seconds=app_settings.workflow_approval_ttl_s)
    params_hash = compute_params_hash(action, subject, run.assessment_id, run.product_id, expires_at)

    # Check for existing pending approval with same hash (replay protection).
    existing = db.scalars(
        select(WorkflowApproval).where(
            WorkflowApproval.workflow_run_id == run_id,
            WorkflowApproval.action == action,
            WorkflowApproval.params_hash == params_hash,
            WorkflowApproval.decision == "pending",
        )
    ).first()
    if existing is not None:
        return existing

    approval = WorkflowApproval(
        workflow_run_id=run_id,
        assessment_id=run.assessment_id,
        action=action,
        subject=subject,
        params_hash=params_hash,
        decision="pending",
        expires_at=expires_at.replace(tzinfo=None),  # SQLite stores naive; compare with _ensure_aware
        created_at=utcnow().replace(tzinfo=None),
    )
    db.add(approval)
    db.flush()  # get approval.id

    # Append-only audit event.
    event = WorkflowApprovalEvent(
        approval_id=approval.id,
        workflow_run_id=run_id,
        event="requested",
        actor_id=actor_id,
        detail={"action": action, "subject_keys": list(subject.keys())},
        created_at=utcnow(),
    )
    db.add(event)
    db.commit()
    return approval


def decide_approval(db: Session, approval_id: str, decision: str, actor_id: str) -> WorkflowApproval:
    """Decide an approval. Validates: not expired, not already decided, binding intact.
    Returns the updated approval. Raises on invalid decision."""
    if decision not in ("approved", "denied"):
        raise ValueError("Decision must be 'approved' or 'denied'")

    approval = db.get(WorkflowApproval, approval_id)
    if approval is None:
        raise LookupError("Approval not found")

    # Check expiry.
    expires_at = _ensure_aware(approval.expires_at)
    if expires_at < datetime.now(UTC):
        # Mark expired and audit.
        approval.decision = "expired"
        approval.decided_by = actor_id
        approval.decided_at = utcnow().replace(tzinfo=None)
        event = WorkflowApprovalEvent(
            approval_id=approval.id,
            workflow_run_id=approval.workflow_run_id,
            event="expired",
            actor_id=actor_id,
            detail={"reason": "TTL exceeded"},
            created_at=utcnow().replace(tzinfo=None),
        )
        db.add(event)
        db.commit()
        raise ValueError("Approval expired")

    # Check already decided (single-use).
    if approval.decision != "pending":
        raise ValueError(f"Approval already {approval.decision}")

    # Verify binding: recompute hash from live state.
    run = db.get(AgentWorkflowRun, approval.workflow_run_id)
    if run is None:
        raise LookupError("Workflow run not found")
    expected_hash = compute_params_hash(approval.action, approval.subject, approval.assessment_id, run.product_id, approval.expires_at)
    if expected_hash != approval.params_hash:
        # Binding tampered — deny and audit.
        approval.decision = "denied"
        approval.decided_by = actor_id
        approval.decided_at = utcnow().replace(tzinfo=None)
        event = WorkflowApprovalEvent(
            approval_id=approval.id,
            workflow_run_id=approval.workflow_run_id,
            event="denied",
            actor_id=actor_id,
            detail={"reason": "Binding mismatch"},
            created_at=utcnow().replace(tzinfo=None),
        )
        db.add(event)
        audit.record(db, actor_id, "workflow.approval.denied", "workflow_approval", approval.id, {"reason": "binding_mismatch"})
        db.commit()
        raise ValueError("Approval binding mismatch")

    # Apply decision via conditional UPDATE (race-safe).
    updated = db.execute(
        update(WorkflowApproval)
        .where(WorkflowApproval.id == approval_id, WorkflowApproval.decision == "pending")
        .values(decision=decision, decided_by=actor_id, decided_at=utcnow().replace(tzinfo=None))
    )
    if updated.rowcount == 0:
        db.rollback()
        raise ValueError("Approval already decided")

    # Append-only audit event.
    event = WorkflowApprovalEvent(
        approval_id=approval.id,
        workflow_run_id=approval.workflow_run_id,
        event=decision,
        actor_id=actor_id,
        detail={"action": approval.action},
        created_at=utcnow().replace(tzinfo=None),
    )
    db.add(event)
    audit.record(db, actor_id, f"workflow.approval.{decision}", "workflow_approval", approval.id, {"action": approval.action})

    # If approved, enqueue a resume job for the workflow.
    if decision == "approved":
        from app import jobs
        from app.models import Job

        jobs.enqueue(db, "workflow.resume", run.owner_id, run.product_id, {"workflow_run_id": run.id, "kind": "approval", "ref": approval.id})

    db.commit()
    db.refresh(approval)
    return approval


def get_approval(db: Session, approval_id: str) -> WorkflowApproval | None:
    return db.get(WorkflowApproval, approval_id)


def list_approvals(db: Session, run_id: str) -> list[WorkflowApproval]:
    return list(db.scalars(select(WorkflowApproval).where(WorkflowApproval.workflow_run_id == run_id).order_by(WorkflowApproval.created_at.desc())))
