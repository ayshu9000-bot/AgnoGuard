"""Controlled Release & Deployment Operations API for AgnoGuard."""

from datetime import UTC, datetime
from typing import Annotated, Any, get_args
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deployments.execution import ControlledDeploymentService, DeploymentExecutionError
from ..deployments.monitoring import HealthMonitor
from ..deployments.planner import DeploymentPlanningAgent, DeploymentPlanningError
from ..deployments.rollback import RollbackError, RollbackManager
from ..deployments.schemas import (
    DeploymentApprovalRecord,
    DeploymentApprovalRequest,
    DeploymentEnvironment,
    DeploymentHealthCheck,
    DeploymentPlan,
    DeploymentRecord,
    DeploymentStrategy,
    RollbackRecord,
)
from ..governance.passport import ReleasePassport, verify_release_passport
from ..models import Assessment, Deployment, Product
from ..security import User, current_user
from .products import get_owned

router = APIRouter(prefix="/deployments", tags=["deployments"])

planner = DeploymentPlanningAgent()
execution_service = ControlledDeploymentService()
rollback_manager = RollbackManager()
health_monitor = HealthMonitor()


class CreatePlanRequest(BaseModel):
    assessment_id: str
    target_environment: DeploymentEnvironment = "staging"
    strategy_override: DeploymentStrategy | None = None


class ApproveDeploymentPayload(BaseModel):
    req: DeploymentApprovalRequest
    plan: DeploymentPlan


class ExecuteDeploymentRequest(BaseModel):
    plan: DeploymentPlan
    # Omit to use the passport stored with the plan's assessment (what the UI does).
    passport: ReleasePassport | None = None
    approval: DeploymentApprovalRecord
    current_version: str | None = None


class ExecuteRollbackRequest(BaseModel):
    reason: str = "Operator initiated rollback"
    authorized: bool = True


def _stored_passport(db: Session, assessment_id: str) -> dict[str, Any] | None:
    assessment = db.get(Assessment, assessment_id)
    return (assessment.workflow_state or {}).get("metadata", {}).get("release_passport") if assessment else None


@router.get("/options")
def deployment_options(_: User = Depends(current_user)) -> dict[str, list[str]]:
    """The environments and strategies a deployment can use (the UI offers exactly these)."""
    return {"environments": list(get_args(DeploymentEnvironment)), "strategies": list(get_args(DeploymentStrategy))}


@router.post("/plan", response_model=DeploymentPlan)
def generate_deployment_plan(
    req: CreatePlanRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> DeploymentPlan:
    """Evaluates release passport for an assessment and creates a structured deployment plan."""
    assessment = db.get(Assessment, req.assessment_id)
    if not assessment:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Assessment '{req.assessment_id}' not found.")

    product = get_owned(db, assessment.product_id, user)

    # Retrieve Release Passport from assessment metadata
    passport_data = (assessment.workflow_state or {}).get("metadata", {}).get("release_passport")
    if not passport_data:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Assessment '{req.assessment_id}' does not have a generated Release Passport. Complete release governance first.",
        )

    try:
        plan = planner.plan_deployment(
            passport=passport_data,
            discovery_info=product.discovery,
            target_environment=req.target_environment,
            strategy_override=req.strategy_override,
        )
        return plan
    except DeploymentPlanningError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e))


@router.post("/approve", response_model=DeploymentApprovalRecord)
def approve_deployment(
    payload: ApproveDeploymentPayload,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> DeploymentApprovalRecord:
    """Submits authenticated human approval or rejection for a deployment plan."""
    try:
        approval = execution_service.create_approval_record(
            request=payload.req,
            plan=payload.plan,
            approved_by_user_id=user.email or user.id,
        )
        return approval
    except DeploymentExecutionError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))


@router.post("/execute", response_model=DeploymentRecord)
def execute_deployment(
    req: ExecuteDeploymentRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> DeploymentRecord:
    """Executes an approved deployment plan with strict pre-deployment validation."""
    get_owned(db, req.plan.product_id, user)
    passport = req.passport
    if passport is None:
        stored = _stored_passport(db, req.plan.assessment_id)
        if not stored:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "This assessment has no Release Passport. Complete release governance first.")
        passport = ReleasePassport.model_validate(stored)
    try:
        record = execution_service.execute_deployment(
            plan=req.plan,
            passport=passport,
            approval=req.approval,
            current_version=req.current_version,
        )

        # Persist to database
        db_dep = Deployment(
            id=record.deployment_id,
            product_id=record.product_id,
            assessment_id=record.assessment_id,
            plan_id=record.plan_id,
            passport_id=passport.passport_id,
            environment=record.environment,
            strategy=record.strategy,
            status=record.status,
            version=record.version,
            previous_version=record.previous_version,
            container_id=record.container_id,
            port=record.port,
            started_at=datetime.fromisoformat(record.started_at),
            completed_at=datetime.fromisoformat(record.completed_at) if record.completed_at else None,
            plan_json=req.plan.model_dump(),
            approval_json=req.approval.model_dump(),
            health_checks=[h.model_dump() for h in record.health_checks],
            rollback_json=record.rollback.model_dump() if record.rollback else None,
            evidence_manifest=record.evidence_manifest,
            logs=record.logs,
            status_detail=record.status_detail,
        )
        db.add(db_dep)
        db.commit()

        return record
    except DeploymentExecutionError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))


@router.get("/{deployment_id}", response_model=DeploymentRecord)
def get_deployment(
    deployment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> DeploymentRecord:
    """Retrieves deployment record and execution details."""
    d = db.get(Deployment, deployment_id)
    if not d:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Deployment '{deployment_id}' not found.")

    product = get_owned(db, d.product_id, user)
    p_name = product.name if product else d.product_id

    return DeploymentRecord(
        deployment_id=d.id,
        plan_id=d.plan_id,
        product_id=d.product_id,
        product_name=p_name,
        assessment_id=d.assessment_id,
        environment=d.environment,
        strategy=d.strategy,
        status=d.status,
        version=d.version,
        previous_version=d.previous_version,
        container_id=d.container_id,
        port=d.port,
        started_at=d.started_at.isoformat() if d.started_at else "",
        completed_at=d.completed_at.isoformat() if d.completed_at else None,
        approval=DeploymentApprovalRecord.model_validate(d.approval_json) if d.approval_json else None,
        health_checks=[DeploymentHealthCheck.model_validate(h) for h in (d.health_checks or [])],
        rollback=RollbackRecord.model_validate(d.rollback_json) if d.rollback_json else None,
        evidence_manifest=d.evidence_manifest or [],
        logs=d.logs or [],
        status_detail=d.status_detail or "",
    )


@router.get("/product/{product_id}", response_model=list[DeploymentRecord])
def list_product_deployments(
    product_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> list[DeploymentRecord]:
    """Retrieves deployment history for a product."""
    product = get_owned(db, product_id, user)
    p_name = product.name if product else product_id

    rows = db.scalars(
        select(Deployment).where(Deployment.product_id == product_id).order_by(Deployment.started_at.desc())
    ).all()

    return [
        DeploymentRecord(
            deployment_id=d.id,
            plan_id=d.plan_id,
            product_id=d.product_id,
            product_name=p_name,
            assessment_id=d.assessment_id,
            environment=d.environment,
            strategy=d.strategy,
            status=d.status,
            version=d.version,
            previous_version=d.previous_version,
            container_id=d.container_id,
            port=d.port,
            started_at=d.started_at.isoformat() if d.started_at else "",
            completed_at=d.completed_at.isoformat() if d.completed_at else None,
            approval=DeploymentApprovalRecord.model_validate(d.approval_json) if d.approval_json else None,
            health_checks=[DeploymentHealthCheck.model_validate(h) for h in (d.health_checks or [])],
            rollback=RollbackRecord.model_validate(d.rollback_json) if d.rollback_json else None,
            evidence_manifest=d.evidence_manifest or [],
            logs=d.logs or [],
            status_detail=d.status_detail or "",
        )
        for d in rows
    ]


@router.post("/{deployment_id}/rollback", response_model=DeploymentRecord)
def trigger_rollback(
    deployment_id: str,
    req: ExecuteRollbackRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> DeploymentRecord:
    """Executes an authenticated, human-authorized rollback for a deployment."""
    d = db.get(Deployment, deployment_id)
    if not d:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Deployment '{deployment_id}' not found.")
    get_owned(db, d.product_id, user)

    if not req.authorized:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Rollback requires explicit human authorization.")

    current_rec = get_deployment(deployment_id, db, user)
    try:
        updated_rec, rollback_rec = rollback_manager.execute_authorized_rollback(
            deployment=current_rec,
            authorized_by=user.email or user.id,
            reason=req.reason,
        )

        d.status = updated_rec.status
        d.status_detail = updated_rec.status_detail
        d.rollback_json = rollback_rec.model_dump()
        d.logs = updated_rec.logs
        db.commit()

        return updated_rec
    except RollbackError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))


@router.get("/{deployment_id}/health", response_model=list[DeploymentHealthCheck])
def get_deployment_live_health(
    deployment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> list[DeploymentHealthCheck]:
    """Runs live health probes on an active deployment instance."""
    d = db.get(Deployment, deployment_id)
    if not d:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Deployment '{deployment_id}' not found.")
    get_owned(db, d.product_id, user)

    from ..config import settings

    target_url = f"http://{settings.deployment_host}:{d.port or settings.default_app_port}"
    h_http = health_monitor.check_http_endpoint(target_url)
    h_cnt = health_monitor.check_container_health(d.container_id)
    h_sys = health_monitor.check_system_metrics()
    h_log = health_monitor.check_application_logs(d.logs or [])

    return [h_http, h_cnt, h_sys, h_log]
