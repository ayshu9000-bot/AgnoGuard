"""Release Passport and Governance REST API."""

import json
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..governance.history import ReleaseDiff, compute_release_diff
from ..governance.passport import (
    ReleasePassport,
    generate_release_passport,
    verify_release_passport,
)
from ..governance.policy_engine import evaluate_release_policy
from ..models import Assessment, Product, TestResult, TestRun
from ..orchestration.state import create_initial_engineering_state
from ..security import User, current_user

router = APIRouter(prefix="/assessments", tags=["passport"])


class VerifyPassportRequest(BaseModel):
    passport: dict[str, Any]


class VerifyPassportResponse(BaseModel):
    valid: bool
    detail: str
    passport_id: str | None = None


def _build_passport_from_db(db: Session, assessment: Assessment) -> ReleasePassport:
    """Builds a verified ReleasePassport from database records for an assessment."""
    product = db.get(Product, assessment.product_id)
    product_name = product.name if product else f"Product {assessment.product_id}"

    # Build an EngineeringState snapshot from runs and results
    state = create_initial_engineering_state(
        workflow_run_id=f"wf_{assessment.id}",
        assessment_id=assessment.id,
        product_id=assessment.product_id,
        owner_id=assessment.owner_id or "usr_owner",
    )

    runs = db.scalars(select(TestRun).where(TestRun.assessment_id == assessment.id)).all()
    from ..orchestration.schemas.state_schemas import CheckStateRecord, FindingRecord

    check_states = {}
    findings = []

    for r in runs:
        chk_id = f"chk_{r.id}"
        outcome_val = "passed" if r.status == "completed" else "not-passed"
        subgraph_val = "security" if r.capability in ("sast", "secrets", "dependencies", "configuration", "dast", "security") else ("devops" if r.capability == "deployment" else "qa")

        check_states[chk_id] = CheckStateRecord(
            check_execution_id=chk_id,
            capability=r.capability,
            subgraph=subgraph_val,
            status="done" if r.status == "completed" else "failed",
            outcome=outcome_val,
            run_id=r.id,
            detail=r.status_detail or f"{r.capability} run {r.status}",
        )

        results = db.scalars(select(TestResult).where(TestResult.run_id == r.id, TestResult.status == "failed")).all()
        for res in results:
            findings.append(
                FindingRecord(
                    finding_id=f"fnd_{res.id}",
                    source=r.tool or r.capability,
                    severity=res.severity if res.severity in ("critical", "high", "medium", "low", "info") else "medium",
                    title=res.name[:200],
                    description=(res.description or res.error or "Finding detected")[:2000],
                    fingerprint=f"fp_{res.id}",
                )
            )

    state["check_states"] = check_states
    state["findings"] = findings
    state["metadata"] = {"product_name": product_name}

    eval_result = evaluate_release_policy(state)
    return generate_release_passport(state, eval_result, product_name=product_name)


@router.get("/{assessment_id}/passport", response_model=ReleasePassport)
def get_release_passport(
    assessment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> ReleasePassport:
    """Retrieves the cryptographically signed Release Passport for an assessment."""
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assessment not found")

    return _build_passport_from_db(db, assessment)


@router.post("/passport/verify", response_model=VerifyPassportResponse)
def verify_passport_endpoint(
    body: VerifyPassportRequest,
    _: User = Depends(current_user),
) -> VerifyPassportResponse:
    """Verifies cryptographic signature and evidence chain root of a Release Passport."""
    is_valid, msg = verify_release_passport(body.passport)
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

    curr_passport = _build_passport_from_db(db, curr_assessment)
    base_passport = _build_passport_from_db(db, base_assessment)

    return compute_release_diff(baseline=base_passport, target=curr_passport)
