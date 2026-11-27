"""Workflow approvals REST API."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import WorkflowApproval, WorkflowApprovalEvent
from ..orchestration import approvals as approval_service
from ..security import User, current_user, require_admin

router = APIRouter(prefix="/workflow-approvals", tags=["workflow-approvals"])


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    workflow_run_id: str
    assessment_id: str
    action: str
    subject: dict[str, Any]
    decision: str
    decided_by: str | None
    decided_at: str | None
    expires_at: str
    created_at: str


class ApprovalEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    approval_id: str
    workflow_run_id: str
    event: str
    actor_id: str | None
    detail: dict[str, Any] | None
    created_at: str


class DecideIn(BaseModel):
    decision: str = Field(..., pattern="^(approved|denied)$")


class RequestApprovalIn(BaseModel):
    action: str = Field(..., min_length=1, max_length=50)
    subject: dict[str, Any] = Field(default_factory=dict)


@router.post("/workflow-runs/{run_id}/request-approval", response_model=ApprovalOut)
def request_approval(run_id: str, body: RequestApprovalIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Request approval for a sensitive action in a workflow run."""
    try:
        approval = approval_service.request_approval(db, run_id, body.action, body.subject, user.id)
        return ApprovalOut.model_validate(approval)
    except LookupError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get("/{approval_id}", response_model=ApprovalOut)
def get_approval(approval_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Get approval details."""
    approval = approval_service.get_approval(db, approval_id)
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found")
    return ApprovalOut.model_validate(approval)


@router.post("/{approval_id}/decide", response_model=ApprovalOut)
def decide_approval(approval_id: str, body: DecideIn, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """Decide an approval (admin only). Validates binding, expiry, single-use."""
    try:
        approval = approval_service.decide_approval(db, approval_id, body.decision, user.id)
        # Hook: if approved, the service already enqueued a resume job; this is a safety net.
        from ..orchestration import resume as _orchestrator

        _orchestrator.on_approval_decided_safely(db, approval)
        return ApprovalOut.model_validate(approval)
    except LookupError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/{approval_id}/events", response_model=list[ApprovalEventOut])
def get_approval_events(approval_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Get the immutable audit trail for an approval."""
    approval = approval_service.get_approval(db, approval_id)
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found")
    events = list(db.scalars(select(WorkflowApprovalEvent).where(WorkflowApprovalEvent.approval_id == approval_id).order_by(WorkflowApprovalEvent.created_at)))
    return [ApprovalEventOut.model_validate(e) for e in events]
