"""Autonomous Product Assessment & Live Execution REST + SSE API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import Assessment
from ..orchestration import autonomous
from ..orchestration.events import stream_assessment_events
from ..security import User, current_user, require_admin
from .products import get_owned

router = APIRouter(tags=["autonomous-assessment"])


class AutonomousStartIn(BaseModel):
    task_prompt: str = Field(min_length=3, max_length=2000)


class AutonomousApproveIn(BaseModel):
    approval_id: str = Field(min_length=1, max_length=64)
    decision: str = Field(..., pattern="^(approved|denied)$")


@router.post("/products/{product_id}/assessments/autonomous", status_code=status.HTTP_201_CREATED)
def start_autonomous(
    product_id: str,
    body: AutonomousStartIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    product = get_owned(db, product_id, user)
    try:
        out = autonomous.start_autonomous_assessment(
            db,
            product=product,
            task_prompt=body.task_prompt.strip(),
            owner_email=user.email,
            user_id=user.id,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    audit.record(
        db,
        user.id,
        "assessment.autonomous.start",
        "assessment",
        out["assessmentId"],
        {"productId": product_id, "domains": out["plan"]["domains"]},
        request,
    )
    return out


@router.get("/assessments/{assessment_id}/autonomous")
def get_autonomous(
    assessment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    get_owned(db, assessment.product_id, user)
    return autonomous.get_autonomous_snapshot(db, assessment_id)


@router.get("/assessments/{assessment_id}/agents")
def list_assessment_agents(
    assessment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    """Every registered agent and what it did in this assessment (selected, ran, finished, ...)."""
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    get_owned(db, assessment.product_id, user)
    return autonomous.assessment_agents(db, assessment_id)


@router.get("/assessments/{assessment_id}/autonomous/events")
def stream_autonomous_events(
    assessment_id: str,
    after_seq: int = Query(default=0, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> StreamingResponse:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    get_owned(db, assessment.product_id, user)

    cursor = after_seq
    if cursor == 0 and last_event_id and last_event_id.isdigit():
        cursor = int(last_event_id)

    return StreamingResponse(
        stream_assessment_events(assessment_id, after_seq=cursor),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/assessments/{assessment_id}/autonomous/approve")
def approve_autonomous(
    assessment_id: str,
    body: AutonomousApproveIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
) -> dict[str, Any]:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    get_owned(db, assessment.product_id, user)
    try:
        out = autonomous.approve_autonomous(db, assessment_id, body.approval_id, body.decision, user.id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    audit.record(db, user.id, "assessment.autonomous.approve", "assessment", assessment_id, body.model_dump(), request)
    return out


@router.post("/assessments/{assessment_id}/autonomous/cancel")
def cancel_autonomous(
    assessment_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    get_owned(db, assessment.product_id, user)
    try:
        out = autonomous.cancel_autonomous(db, assessment_id, user.id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    audit.record(db, user.id, "assessment.autonomous.cancel", "assessment", assessment_id, {}, request)
    return out
