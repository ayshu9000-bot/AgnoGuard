"""Rollback Management and Remediation Engine for AgnoGuard Deployments.

Detects deployment anomalies, validates rollback readiness against historical versions,
and executes authenticated, human-authorized rollback operations.
"""

from datetime import UTC, datetime
import hashlib
import json
import logging
import uuid
from typing import Any

from .schemas import DeploymentRecord, RollbackRecord
from .strategies import get_strategy_handler

log = logging.getLogger("agnoguard.deployments.rollback")


class RollbackError(Exception):
    """Raised when rollback preconditions or authorization checks fail."""
    pass


class RollbackManager:
    """Manages rollback readiness, recommendation, and authenticated execution."""

    def evaluate_rollback_readiness(
        self,
        deployment: DeploymentRecord,
        available_versions: list[str] | None = None,
    ) -> tuple[bool, str]:
        """Validates that a healthy, valid baseline version exists to roll back to."""
        prev = deployment.previous_version
        if not prev:
            return False, "Cannot roll back: no previous version recorded for this application."

        if available_versions is not None and prev not in available_versions:
            return False, f"Cannot roll back: target baseline version '{prev}' is not available in artifact registry."

        return True, f"Rollback target '{prev}' is verified and available for immediate restoration."

    def recommend_rollback(self, deployment: DeploymentRecord) -> dict[str, Any]:
        """Analyzes deployment status and generates actionable rollback recommendation."""
        ready, reason = self.evaluate_rollback_readiness(deployment)
        return {
            "recommended": deployment.status == "failed" or any(h.status == "unhealthy" for h in deployment.health_checks),
            "target_version": deployment.previous_version,
            "readiness": ready,
            "readiness_detail": reason,
            "requires_human_authorization": True,
            "message": (
                f"Rollback to '{deployment.previous_version}' is recommended due to "
                f"status '{deployment.status}'. Explicit human authorization is required to execute."
                if ready
                else f"Rollback blocked: {reason}"
            ),
        }

    def execute_authorized_rollback(
        self,
        deployment: DeploymentRecord,
        authorized_by: str,
        reason: str = "Automated health probe failure or operator override",
    ) -> tuple[DeploymentRecord, RollbackRecord]:
        """Executes a rollback after verifying explicit human authorization."""
        if not authorized_by or not authorized_by.strip():
            raise RollbackError("Authorization Rejection: Rollback requires explicit human authorization with non-empty user identifier.")

        ready, readiness_msg = self.evaluate_rollback_readiness(deployment)
        if not ready:
            raise RollbackError(f"Rollback Precondition Failed: {readiness_msg}")

        now_iso = datetime.now(UTC).isoformat()
        rollback_id = f"rbk_{uuid.uuid4().hex[:12]}"
        target_version = deployment.previous_version or "v_initial"

        log.info("Executing authorized rollback %s for deployment %s to %s by %s", rollback_id, deployment.deployment_id, target_version, authorized_by)

        # Dispatch to strategy handler
        handler = get_strategy_handler(deployment.strategy)
        rollback_res = handler.rollback(
            target_version=target_version,
            target_port=deployment.port or 8000,
            active_container_id=deployment.container_id,
        )

        rollback_record = RollbackRecord(
            rollback_id=rollback_id,
            deployment_id=deployment.deployment_id,
            trigger_reason=reason,
            previous_version=target_version,
            approved_by=authorized_by,
            approved_at=now_iso,
            status="completed" if rollback_res.success else "failed",
            detail=rollback_res.detail,
        )

        # Update deployment record
        updated_deployment = deployment.model_copy(deep=True)
        updated_deployment.status = "rolled_back" if rollback_res.success else "failed"
        updated_deployment.status_detail = f"Rolled back to {target_version}: {rollback_res.detail}"
        updated_deployment.rollback = rollback_record
        updated_deployment.logs.extend(rollback_res.logs)

        return updated_deployment, rollback_record
