"""Controlled Deployment Execution Service for AgnoGuard.

Coordinates pre-deployment governance gating, authenticated approval validation,
strategy-based rollout execution, post-deployment health checks, and cryptographic evidence generation.
"""

from datetime import UTC, datetime, timedelta
import hashlib
import json
import logging
import uuid
from typing import Any

from .monitoring import HealthMonitor
from .planner import compute_plan_hash
from .schemas import (
    DeploymentApprovalRecord,
    DeploymentApprovalRequest,
    DeploymentEnvironment,
    DeploymentPlan,
    DeploymentRecord,
    DeploymentStatus,
)
from .strategies import get_strategy_handler
from ..governance.passport import ReleasePassport, verify_release_passport

log = logging.getLogger("agnoguard.deployments.execution")


class DeploymentExecutionError(Exception):
    """Raised when pre-deployment validation, approval verification, or execution fails."""
    pass


class ControlledDeploymentService:
    """Enterprise-grade, security-gated deployment orchestrator."""

    def __init__(self, monitor: HealthMonitor | None = None):
        self.monitor = monitor or HealthMonitor()

    def create_approval_record(
        self,
        request: DeploymentApprovalRequest,
        plan: DeploymentPlan,
        approved_by_user_id: str,
        expiry_minutes: int = 60,
    ) -> DeploymentApprovalRecord:
        """Validates approval preconditions and issues an immutable, time-bounded approval token."""
        if not approved_by_user_id or not approved_by_user_id.strip():
            raise DeploymentExecutionError("Approval Rejection: Missing authenticated user identity for approval.")

        if request.plan_id != plan.plan_id:
            raise DeploymentExecutionError(f"Approval Rejection: Plan ID mismatch ('{request.plan_id}' != '{plan.plan_id}').")

        if request.passport_id != plan.passport_id:
            raise DeploymentExecutionError(f"Approval Rejection: Passport ID mismatch ('{request.passport_id}' != '{plan.passport_id}').")

        # Production gate enforcement
        if plan.target_environment == "production" and not request.override_production_gate:
            raise DeploymentExecutionError(
                "Production Gate: Production deployment requires explicit override authorization flag ('override_production_gate=True')."
            )

        now = datetime.now(UTC)
        expires_at = now + timedelta(minutes=expiry_minutes)
        plan_hash = compute_plan_hash(plan)

        # Generate cryptographic binding token
        token_material = f"{plan.plan_id}:{plan.passport_id}:{plan_hash}:{approved_by_user_id}:{expires_at.isoformat()}"
        approval_token = hashlib.sha256(token_material.encode("utf-8")).hexdigest()

        return DeploymentApprovalRecord(
            approval_id=f"appr_{uuid.uuid4().hex[:12]}",
            plan_id=plan.plan_id,
            passport_id=plan.passport_id,
            target_environment=plan.target_environment,
            status=request.decision,
            decided_by=approved_by_user_id,
            decided_at=now.isoformat(),
            expires_at=expires_at.isoformat(),
            comment=request.comment,
            plan_sha256=plan_hash,
            token=approval_token,
        )

    def validate_pre_deployment(
        self,
        plan: DeploymentPlan,
        passport: ReleasePassport | dict[str, Any],
        approval: DeploymentApprovalRecord | None,
    ) -> tuple[bool, str]:
        """Strict fail-closed pre-deployment validation gate."""
        # 1. Verify Passport Cryptographic Signature
        is_valid_psp, psp_msg = verify_release_passport(passport)
        if not is_valid_psp:
            return False, f"Release Passport verification failed: {psp_msg}"

        if isinstance(passport, dict):
            psp = ReleasePassport.model_validate(passport)
        else:
            psp = passport

        # 2. Verify Governance Verdict
        if psp.verdict != "pass":
            return False, f"Governance Rejection: Release Passport verdict is '{psp.verdict}'. Deployment disallowed."

        # 3. Verify Plan Binding to Passport
        if plan.passport_id != psp.passport_id or plan.passport_signature != psp.signature:
            return False, "Plan Tamper Error: Deployment plan is not bound to the provided Release Passport."

        # 4. Verify Approval Existence
        if not approval:
            return False, "Approval Rejection: Consequential deployment requires human authorization."

        if approval.status != "approved":
            return False, f"Approval Rejection: Deployment approval status is '{approval.status}' (comment: '{approval.comment}')."

        # 5. Verify Approval Expiration
        now_iso = datetime.now(UTC).isoformat()
        if approval.expires_at < now_iso:
            return False, f"Approval Expired: Approval token expired at {approval.expires_at} (current time: {now_iso})."

        # 6. Verify Plan Hash Immutability (Anti-Tamper & Anti-Replay)
        current_plan_hash = compute_plan_hash(plan)
        if approval.plan_sha256 != current_plan_hash:
            return False, "Plan Mutation Detected: Deployment plan was modified after approval was granted."

        # 7. Production Hard Gate
        if plan.target_environment == "production":
            log.warning("Pre-deployment validation passed for PRODUCTION environment under explicit human approval.")

        return True, "Pre-deployment validation passed: Passport, policy, and human authorization verified."

    def execute_deployment(
        self,
        plan: DeploymentPlan,
        passport: ReleasePassport | dict[str, Any],
        approval: DeploymentApprovalRecord,
        current_version: str | None = None,
        current_port: int | None = None,
    ) -> DeploymentRecord:
        """Executes approved deployment according to the planned strategy and generates audit evidence."""
        from ..config import settings

        port = current_port if current_port is not None else settings.default_app_port
        # 1. Gate check
        valid, msg = self.validate_pre_deployment(plan, passport, approval)
        if not valid:
            raise DeploymentExecutionError(f"Deployment Precondition Gate Rejected: {msg}")

        deployment_id = f"dep_{uuid.uuid4().hex[:12]}"
        now_iso = datetime.now(UTC).isoformat()

        log.info("Executing deployment %s for product %s (%s)", deployment_id, plan.product_name, plan.recommended_strategy)

        # 2. Dispatch Strategy Execution
        handler = get_strategy_handler(plan.recommended_strategy, monitor=self.monitor)
        exec_res = handler.execute(plan, current_version=current_version, current_port=port)

        # 3. Generate Audit Evidence Artifact
        evidence_payload = {
            "deployment_id": deployment_id,
            "plan_id": plan.plan_id,
            "passport_id": plan.passport_id,
            "product_id": plan.product_id,
            "environment": plan.target_environment,
            "strategy": plan.recommended_strategy,
            "status": exec_res.status,
            "version": exec_res.version,
            "container_id": exec_res.container_id,
            "port": exec_res.port,
            "health_checks": [h.model_dump() for h in exec_res.health_checks],
            "approved_by": approval.decided_by,
            "timestamp": now_iso,
        }
        evidence_json = json.dumps(evidence_payload, sort_keys=True, indent=2)
        evidence_sha256 = hashlib.sha256(evidence_json.encode("utf-8")).hexdigest()

        evidence_manifest = [
            {
                "artifact_id": f"art_dep_{deployment_id}",
                "name": "deployment_execution_record.json",
                "sha256": evidence_sha256,
                "size_bytes": len(evidence_json.encode("utf-8")),
                "content_type": "application/json",
            }
        ]

        completed_iso = datetime.now(UTC).isoformat()

        return DeploymentRecord(
            deployment_id=deployment_id,
            plan_id=plan.plan_id,
            product_id=plan.product_id,
            product_name=plan.product_name,
            assessment_id=plan.assessment_id,
            environment=plan.target_environment,
            strategy=plan.recommended_strategy,
            status=exec_res.status,
            version=exec_res.version,
            previous_version=current_version,
            container_id=exec_res.container_id,
            port=exec_res.port,
            started_at=now_iso,
            completed_at=completed_iso,
            approval=approval,
            health_checks=exec_res.health_checks,
            rollback=None,
            evidence_manifest=evidence_manifest,
            logs=exec_res.logs,
            status_detail=exec_res.detail,
        )
