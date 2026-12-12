"""Release gate for CI, release approvals, risk exceptions, pentest engagements and gate tokens."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import access, audit, targets
from ..db import get_db
from ..governance.passport import PassportSigningError
from ..governance.release import GateResult, aware, build_gate
from ..models import ApiToken, Assessment, PentestEngagement, ReleaseApproval, RiskException, TestRun
from ..models import User as UserRow
from ..schemas import Camel
from ..security import COOKIE, User, current_user, require_admin, session_user, to_identity
from .products import get_owned

router = APIRouter(prefix="/release", tags=["release"])

MAX_EXCEPTION_DAYS = 90
MAX_ENGAGEMENT_DAYS = 14
MAX_TOKEN_DAYS = 90


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def gate_reader(request: Request, db: Session = Depends(get_db)) -> User:
    """A signed-in user, or a CI token. Tokens are accepted here and nowhere else."""
    header = request.headers.get("authorization", "")
    row = None
    if header.startswith("Bearer "):
        token = db.scalars(select(ApiToken).where(ApiToken.token_hash == _hash(header[7:].strip()))).first()
        if token and not token.revoked_at and aware(token.expires_at) > datetime.now(UTC):
            row = db.get(UserRow, token.user_id)
            row = row if row and row.active else None
    else:
        row = session_user(db, request.cookies.get(COOKIE))
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in or send a valid token.")
    user = to_identity(row)
    access.restrict(db, user)
    return user


def _assessment(db: Session, assessment_id: str, user: User) -> Assessment:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    get_owned(db, assessment.product_id, user)
    return assessment


def _gate(db: Session, assessment: Assessment) -> GateResult:
    try:
        return build_gate(db, assessment)
    except PassportSigningError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


def _gate_out(result: GateResult) -> dict[str, Any]:
    passport = result.passport
    reasons = list(passport.verdict_reasons)
    if result.rejected:
        reasons.append("An approver rejected this release.")
    elif passport.verdict == "pass" and not result.approved:
        reasons.append("Waiting for approval by an admin who did not take part in this assessment.")
    return {
        "releasable": result.releasable,
        "verdict": passport.verdict,
        "approved": result.approved,
        "reasons": reasons,
        "artifactDigest": passport.artifact_digest,
        "sourceDigest": passport.source_snapshot_digest,
        "findings": result.findings,
        "passport": passport.model_dump(),
    }


@router.get("/assessments/{assessment_id}/gate")
def gate(assessment_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(gate_reader)) -> dict[str, Any]:
    result = _gate(db, _assessment(db, assessment_id, user))
    audit.record(db, user.id, "release.gate", "assessment", assessment_id, {"releasable": result.releasable, "verdict": result.passport.verdict}, request)
    return _gate_out(result)


class ApprovalIn(Camel):
    decision: Literal["approve", "reject"]
    comment: str = Field(default="", max_length=1000)


@router.post("/assessments/{assessment_id}/approvals", status_code=status.HTTP_201_CREATED)
def approve_release(assessment_id: str, body: ApprovalIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)) -> dict[str, Any]:
    assessment = _assessment(db, assessment_id, user)
    participants = {assessment.owner_id, *db.scalars(select(TestRun.owner_id).where(TestRun.assessment_id == assessment.id))}
    if user.id in participants:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You requested or ran this assessment, so someone else must decide on it.")
    result = _gate(db, assessment)
    if body.decision == "approve" and result.passport.verdict != "pass":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a release that passes the gate can be approved.")
    row = ReleaseApproval(assessment_id=assessment.id, approver_id=user.id, decision=body.decision, comment=body.comment, binding_hash=result.binding_hash)
    db.add(row)
    db.commit()
    audit.record(db, user.id, f"release.{body.decision}", "assessment", assessment.id, {"approvalId": row.id, "binding": row.binding_hash}, request)
    return {"id": row.id, "decision": row.decision}


class ExceptionIn(Camel):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    rationale: str = Field(min_length=10, max_length=2000)
    compensating_control: str = Field(min_length=5, max_length=2000)
    expires_at: datetime


class DecisionIn(Camel):
    decision: Literal["approve", "reject"]


def _exception_out(row: RiskException) -> dict[str, Any]:
    return {
        "id": row.id, "productId": row.product_id, "fingerprint": row.fingerprint, "rationale": row.rationale,
        "compensatingControl": row.compensating_control, "status": row.status, "requestedBy": row.requested_by,
        "approvedBy": row.approved_by, "expiresAt": aware(row.expires_at).isoformat(),
    }  # fmt: skip


@router.get("/products/{product_id}/exceptions")
def list_exceptions(product_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> list[dict[str, Any]]:
    get_owned(db, product_id, user)
    return [_exception_out(r) for r in db.scalars(select(RiskException).where(RiskException.product_id == product_id).order_by(RiskException.created_at.desc()))]


@router.post("/products/{product_id}/exceptions", status_code=status.HTTP_201_CREATED)
def request_exception(product_id: str, body: ExceptionIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict[str, Any]:
    get_owned(db, product_id, user)
    now = datetime.now(UTC)
    if not now < aware(body.expires_at) <= now + timedelta(days=MAX_EXCEPTION_DAYS):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"An exception must expire within {MAX_EXCEPTION_DAYS} days.")
    row = RiskException(
        product_id=product_id, fingerprint=body.fingerprint, rationale=body.rationale,
        compensating_control=body.compensating_control, expires_at=aware(body.expires_at), requested_by=user.id,
    )  # fmt: skip
    db.add(row)
    db.commit()
    audit.record(db, user.id, "exception.request", "exception", row.id, {"product": product_id}, request)
    return _exception_out(row)


def _exception(db: Session, exception_id: str, user: User) -> RiskException:
    row = db.get(RiskException, exception_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Exception not found.")
    get_owned(db, row.product_id, user)
    return row


@router.post("/exceptions/{exception_id}/decision")
def decide_exception(exception_id: str, body: DecisionIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)) -> dict[str, Any]:
    row = _exception(db, exception_id, user)
    if row.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, "This exception was already decided.")
    if row.requested_by == user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can't decide on your own exception.")
    row.status = "approved" if body.decision == "approve" else "rejected"
    row.approved_by = user.id if body.decision == "approve" else None
    db.commit()
    audit.record(db, user.id, f"exception.{body.decision}", "exception", row.id, request=request)
    return _exception_out(row)


@router.post("/exceptions/{exception_id}/revoke")
def revoke_exception(exception_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)) -> dict[str, Any]:
    row = _exception(db, exception_id, user)
    row.status = "revoked"
    db.commit()
    audit.record(db, user.id, "exception.revoke", "exception", row.id, request=request)
    return _exception_out(row)


class EngagementIn(Camel):
    target_url: str = Field(max_length=500)
    starts_at: datetime
    ends_at: datetime


def _engagement_out(row: PentestEngagement) -> dict[str, Any]:
    return {
        "id": row.id, "productId": row.product_id, "targetUrl": row.target_url, "status": row.status,
        "startsAt": aware(row.starts_at).isoformat(), "endsAt": aware(row.ends_at).isoformat(),
        "requestedBy": row.requested_by, "approvedBy": row.approved_by,
    }  # fmt: skip


@router.get("/products/{product_id}/pentest-engagements")
def list_engagements(product_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> list[dict[str, Any]]:
    get_owned(db, product_id, user)
    return [_engagement_out(r) for r in db.scalars(select(PentestEngagement).where(PentestEngagement.product_id == product_id))]


@router.post("/products/{product_id}/pentest-engagements", status_code=status.HTTP_201_CREATED)
def request_engagement(product_id: str, body: EngagementIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict[str, Any]:
    product = get_owned(db, product_id, user)
    key = targets.origin(body.target_url)
    if key is None or key not in targets.registered_origins(db, user):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The target must be this product's running sandbox or authorized live URL.")
    if product.target_environment == "production" and product.target_url and targets.origin(product.target_url) == key:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Intrusive testing of production is not allowed.")
    starts, ends = aware(body.starts_at), aware(body.ends_at)
    if not (starts < ends <= starts + timedelta(days=MAX_ENGAGEMENT_DAYS) and ends > datetime.now(UTC)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Choose a future window of at most {MAX_ENGAGEMENT_DAYS} days.")
    row = PentestEngagement(product_id=product_id, target_url=body.target_url, starts_at=starts, ends_at=ends, requested_by=user.id)
    db.add(row)
    db.commit()
    audit.record(db, user.id, "pentest.engagement.request", "engagement", row.id, {"target": body.target_url}, request)
    return _engagement_out(row)


def _engagement(db: Session, engagement_id: str, user: User) -> PentestEngagement:
    row = db.get(PentestEngagement, engagement_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Engagement not found.")
    get_owned(db, row.product_id, user)
    return row


@router.post("/pentest-engagements/{engagement_id}/decision")
def decide_engagement(engagement_id: str, body: DecisionIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)) -> dict[str, Any]:
    row = _engagement(db, engagement_id, user)
    if row.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, "This engagement was already decided.")
    if row.requested_by == user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can't approve your own engagement.")
    row.status = "approved" if body.decision == "approve" else "rejected"
    row.approved_by = user.id if body.decision == "approve" else None
    db.commit()
    audit.record(db, user.id, f"pentest.engagement.{body.decision}", "engagement", row.id, request=request)
    return _engagement_out(row)


@router.post("/pentest-engagements/{engagement_id}/kill")
def kill_engagement(engagement_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict[str, Any]:
    """Anyone who may change things can stop a pentest; only an approval can start one."""
    row = _engagement(db, engagement_id, user)
    row.status = "killed"
    db.commit()
    audit.record(db, user.id, "pentest.engagement.kill", "engagement", row.id, request=request)
    return _engagement_out(row)


class TokenIn(Camel):
    name: str = Field(min_length=1, max_length=80)
    days: int = Field(default=30, ge=1, le=MAX_TOKEN_DAYS)


@router.get("/tokens")
def list_tokens(db: Session = Depends(get_db), user: User = Depends(current_user)) -> list[dict[str, Any]]:
    """Your own tokens (admins see everyone's). The token itself is never shown again."""
    query = select(ApiToken).order_by(ApiToken.created_at.desc())
    if user.role != "admin":
        query = query.where(ApiToken.user_id == user.id)
    return [
        {"id": r.id, "name": r.name, "userId": r.user_id, "expiresAt": aware(r.expires_at).isoformat(), "revoked": r.revoked_at is not None}
        for r in db.scalars(query)
    ]


@router.post("/tokens", status_code=status.HTTP_201_CREATED)
def create_token(body: TokenIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict[str, Any]:
    token = "agg_" + secrets.token_urlsafe(32)
    row = ApiToken(user_id=user.id, name=body.name, token_hash=_hash(token), expires_at=datetime.now(UTC) + timedelta(days=body.days))
    db.add(row)
    db.commit()
    audit.record(db, user.id, "token.create", "api_token", row.id, {"name": body.name}, request)
    return {"id": row.id, "token": token, "expiresAt": aware(row.expires_at).isoformat()}  # shown once


@router.delete("/tokens/{token_id}")
def revoke_token(token_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict[str, str]:
    row = db.get(ApiToken, token_id)
    if row is None or (row.user_id != user.id and user.role != "admin"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Token not found.")
    row.revoked_at = datetime.now(UTC)
    db.commit()
    audit.record(db, user.id, "token.revoke", "api_token", row.id, request=request)
    return {"id": row.id}
