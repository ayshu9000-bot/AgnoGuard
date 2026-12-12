"""Release Passport and Governance REST API."""

import json
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from .. import audit
from ..governance.history import ReleaseDiff, compute_release_diff
from ..governance.passport import (
    ReleasePassport,
    PassportSigningError,
    verify_release_passport,
)
from ..governance.release import build_gate
from ..models import Assessment
from ..security import User, current_user
from .products import get_owned

router = APIRouter(prefix="/assessments", tags=["passport"])


class VerifyPassportRequest(BaseModel):
    passport: dict[str, Any]


class VerifyPassportResponse(BaseModel):
    valid: bool
    detail: str
    passport_id: str | None = None


def _build_passport_from_db(db: Session, assessment: Assessment) -> ReleasePassport:
    return build_gate(db, assessment).passport


@router.get("/{assessment_id}/passport", response_model=ReleasePassport)
def get_release_passport(
    assessment_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> ReleasePassport:
    """Retrieves the cryptographically signed Release Passport for an assessment."""
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assessment not found")
    get_owned(db, assessment.product_id, user)

    try:
        passport = _build_passport_from_db(db, assessment)
    except PassportSigningError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    audit.record(db, user.id, "passport.issue", "passport", passport.passport_id, {"verdict": passport.verdict, "policyVersion": passport.policy_version}, request)
    return passport


@router.post("/passport/verify", response_model=VerifyPassportResponse)
def verify_passport_endpoint(
    body: VerifyPassportRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> VerifyPassportResponse:
    """Verifies cryptographic signature and evidence chain root of a Release Passport."""
    is_valid, msg = verify_release_passport(body.passport)
    audit.record(db, user.id, "passport.verify", "passport", body.passport.get("passport_id"), {"valid": is_valid}, request)
    return VerifyPassportResponse(
        valid=is_valid,
        detail=msg,
        passport_id=body.passport.get("passport_id"),
    )


@router.get("/{assessment_id}/passport/diff", response_model=ReleaseDiff)
def get_release_passport_diff(
    assessment_id: str,
    baseline_assessment_id: str = Query(..., description="Target baseline assessment ID to compare against"),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> ReleaseDiff:
    """Computes a comparative release diff between current assessment passport and a baseline passport."""
    curr_assessment = db.get(Assessment, assessment_id)
    base_assessment = db.get(Assessment, baseline_assessment_id)

    if curr_assessment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Assessment '{assessment_id}' not found")
    if base_assessment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Baseline assessment '{baseline_assessment_id}' not found")

    get_owned(db, curr_assessment.product_id, user)
    get_owned(db, base_assessment.product_id, user)

    curr_passport = _build_passport_from_db(db, curr_assessment)
    base_passport = _build_passport_from_db(db, base_assessment)

    return compute_release_diff(baseline=base_passport, target=curr_passport)
