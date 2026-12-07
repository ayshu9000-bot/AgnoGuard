"""Deployment Planning Agent for AgnoGuard.

Analyzes application profile, Release Passport, and infrastructure requirements to
generate a deterministic, safe, phased deployment plan with strategy recommendations
and risk mitigations.

The agent reasons about deployment topology and risks, but CANNOT independently authorize deployment.
"""

from datetime import UTC, datetime
import hashlib
import json
import uuid
from typing import Any

from ..config import settings
from .schemas import (
    DeploymentEnvironment,
    DeploymentPlan,
    DeploymentRiskItem,
    DeploymentStep,
    DeploymentStrategy,
)
from ..governance.passport import ReleasePassport, verify_release_passport


class DeploymentPlanningError(Exception):
    """Raised when release criteria or passport validation fails during planning."""
    pass


class DeploymentPlanningAgent:
    """Intelligent agent that assesses release artifacts and formulates deployment plans."""

    def __init__(self, model_provider: Any = None):
        self.model_provider = model_provider

    def plan_deployment(
        self,
        passport: ReleasePassport | dict[str, Any],
        discovery_info: dict[str, Any] | None = None,
        target_environment: DeploymentEnvironment = "staging",
        strategy_override: DeploymentStrategy | None = None,
    ) -> DeploymentPlan:
        """Evaluates Release Passport and generates a structured DeploymentPlan.

        Strict Fail-Closed Rule:
        If passport is missing, tampered, or verdict is 'fail', refuses to generate
        an approved deployment plan.
        """
        # 1. Verify Passport Integrity
        is_valid, verify_msg = verify_release_passport(passport)
        if not is_valid:
            raise DeploymentPlanningError(
                f"Governance Rejection: Release Passport signature verification failed ({verify_msg}). "
                "Deployment planning cannot proceed on unverified or tampered release artifacts."
            )

        if isinstance(passport, dict):
            psp = ReleasePassport.model_validate(passport)
        else:
            psp = passport

        # 2. Check Governance Verdict
        if psp.verdict != "pass":
            raise DeploymentPlanningError(
                f"Governance Rejection: Release Passport verdict is '{psp.verdict.upper()}'. "
                f"Reasons: {'; '.join(psp.verdict_reasons)}. "
                "Deployment cannot be planned for unapproved releases."
            )

        discovery = discovery_info or {}
        app_type = discovery.get("applicationType", "web")
        ports = discovery.get("ports", [8000])
        main_port = ports[0] if ports else 8000

        # 3. Assess Deployment Risks & Dependencies
        risks: list[DeploymentRiskItem] = []
        findings = psp.findings or []
        high_findings = [f for f in findings if f.severity == "high"]
        if high_findings:
            risks.append(
                DeploymentRiskItem(
                    risk_id=f"rsk_{uuid.uuid4().hex[:8]}",
                    severity="high",
                    category="security_residual",
                    description=f"{len(high_findings)} high-severity finding(s) present in release: {high_findings[0].title}",
                    mitigation="Mandate post-deployment DAST scanning and configure runtime network isolation.",
                )
            )

        if target_environment == "production":
            risks.append(
                DeploymentRiskItem(
                    risk_id=f"rsk_{uuid.uuid4().hex[:8]}",
                    severity="critical",
                    category="governance_production",
                    description="Target environment is PRODUCTION. Consequential traffic and availability impact.",
                    mitigation="Requires explicit secondary multi-party authorization and immediate rollback standby.",
                )
            )
        else:
            risks.append(
                DeploymentRiskItem(
                    risk_id=f"rsk_{uuid.uuid4().hex[:8]}",
                    severity="medium",
                    category="environment_isolation",
                    description=f"Deploying to isolated {target_environment} environment.",
                    mitigation="Verify port binding conflicts and sandbox health probes prior to traffic routing.",
                )
            )

        # 4. Determine Strategy & Rationale
        if strategy_override:
            strategy = strategy_override
            rationale = f"Operator explicitly selected '{strategy}' strategy."
        elif target_environment == "production" or app_type in ("web", "api"):
            strategy = "blue-green"
            rationale = (
                "Blue-Green deployment selected: provides zero-downtime cutover on alternate ports, "
                "with instant single-step rollback if post-deployment health probes detect failure."
            )
        elif app_type == "microservice":
            strategy = "canary"
            rationale = "Canary deployment selected: gradually routes canary traffic with real-time health probe tracking."
        else:
            strategy = "rolling"
            rationale = "Rolling deployment selected: gradual instance rollout for containerized workload."

        # 5. Determine Required Infrastructure & Config
        infra = [
            "docker_engine_20+",
            f"port_mapping_{main_port}",
            "container_network_bridge",
            "health_monitor_agent",
        ]
        config_vars = {
            "ENV": target_environment,
            "APP_PORT": str(main_port),
            "LOG_LEVEL": "info" if target_environment == "production" else "debug",
            "PASSPORT_ID": psp.passport_id,
        }

        # 6. Generate Phased Execution Steps
        steps: list[DeploymentStep] = [
            DeploymentStep(
                step_id="step_preval_01",
                order=1,
                name="Pre-Deployment Validation",
                action="validate_environment_and_passport",
                target=target_environment,
                timeout_seconds=30,
                rollback_action="abort_release",
            ),
            DeploymentStep(
                step_id="step_build_02",
                order=2,
                name="Container Artifact Preparation",
                action="prepare_container_image",
                target=f"{psp.product_name.lower().replace(' ', '-')}:{psp.assessment_id[:8]}",
                timeout_seconds=180,
                rollback_action="purge_unregistered_image",
            ),
            DeploymentStep(
                step_id="step_deploy_03",
                order=3,
                name=f"Execute {strategy.title()} Deployment",
                action=f"deploy_{strategy.replace('-', '_')}",
                target=f"container_env_{target_environment}",
                timeout_seconds=120,
                rollback_action="stop_and_remove_new_container",
            ),
            DeploymentStep(
                step_id="step_health_04",
                order=4,
                name="Post-Deployment Health & Startup Verification",
                action="verify_health_probes",
                target=f"http://{settings.deployment_host}:{main_port}",
                timeout_seconds=60,
                rollback_action="execute_instant_traffic_rollback",
            ),
        ]

        rollback_plan = [
            f"Preserve previous container version and image tag.",
            f"In case of probe failure, revert traffic routing to previous port immediately.",
            f"Gracefully stop failed container and harvest stderr logs as evidence.",
            f"Record rollback audit record with cryptographic hash.",
        ]

        plan_id = f"pln_{uuid.uuid4().hex[:12]}"
        now_iso = datetime.now(UTC).isoformat()

        return DeploymentPlan(
            plan_id=plan_id,
            assessment_id=psp.assessment_id,
            product_id=psp.product_id,
            product_name=psp.product_name,
            target_environment=target_environment,
            recommended_strategy=strategy,
            strategy_rationale=rationale,
            required_infrastructure=infra,
            configuration_variables=config_vars,
            risks=risks,
            steps=steps,
            rollback_plan=rollback_plan,
            requires_human_approval=True,
            passport_id=psp.passport_id,
            passport_signature=psp.signature,
            created_at=now_iso,
        )


def compute_plan_hash(plan: DeploymentPlan) -> str:
    """Computes SHA-256 hash of deployment plan to guarantee immutable binding during approval."""
    payload = plan.model_dump_json(exclude={"created_at"})
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
