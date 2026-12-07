"""Pydantic schemas and contracts for AgnoGuard Controlled Release & Deployment Operations."""

from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

DeploymentStrategy = Literal["rolling", "blue-green", "canary"]
DeploymentEnvironment = Literal["local", "staging", "production"]
DeploymentStatus = Literal[
    "planning",
    "pending_approval",
    "approved",
    "rejected",
    "deploying",
    "verifying",
    "healthy",
    "failed",
    "rolling_back",
    "rolled_back",
]
HealthStatus = Literal["healthy", "degraded", "unhealthy", "unknown"]


class DeploymentRiskItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    risk_id: str
    severity: Literal["low", "medium", "high", "critical"]
    category: str
    description: str
    mitigation: str


class DeploymentStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step_id: str
    order: int
    name: str
    action: str
    target: str
    timeout_seconds: int = 60
    rollback_action: str
    required: bool = True


class DeploymentPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str
    assessment_id: str
    product_id: str
    product_name: str
    target_environment: DeploymentEnvironment = "staging"
    recommended_strategy: DeploymentStrategy = "blue-green"
    strategy_rationale: str
    required_infrastructure: list[str] = Field(default_factory=list)
    configuration_variables: dict[str, str] = Field(default_factory=dict)
    risks: list[DeploymentRiskItem] = Field(default_factory=list)
    steps: list[DeploymentStep] = Field(default_factory=list)
    rollback_plan: list[str] = Field(default_factory=list)
    requires_human_approval: bool = True
    passport_id: str
    passport_signature: str
    created_at: str


class DeploymentHealthCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    check_id: str
    check_type: Literal["http_endpoint", "container_status", "system_metrics", "logs_error_rate"]
    target: str
    status: HealthStatus
    latency_ms: float = 0.0
    detail: str = ""
    timestamp: str
    metrics: dict[str, float | str] = Field(default_factory=dict)


class RollbackRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rollback_id: str
    deployment_id: str
    trigger_reason: str
    previous_version: str
    approved_by: str
    approved_at: str
    status: Literal["in_progress", "completed", "failed"]
    evidence_artifact_ids: list[str] = Field(default_factory=list)
    detail: str = ""


class DeploymentApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str
    passport_id: str
    target_environment: DeploymentEnvironment
    decision: Literal["approved", "rejected"]
    comment: str = ""
    override_production_gate: bool = False


class DeploymentApprovalRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approval_id: str
    plan_id: str
    passport_id: str
    target_environment: DeploymentEnvironment
    status: Literal["approved", "rejected"]
    decided_by: str
    decided_at: str
    expires_at: str
    comment: str = ""
    plan_sha256: str  # Binds approval to immutable plan contents
    token: str


class DeploymentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deployment_id: str
    plan_id: str
    product_id: str
    product_name: str
    assessment_id: str
    environment: DeploymentEnvironment
    strategy: DeploymentStrategy
    status: DeploymentStatus
    version: str
    previous_version: str | None = None
    container_id: str | None = None
    port: int | None = None
    started_at: str
    completed_at: str | None = None
    approval: DeploymentApprovalRecord | None = None
    health_checks: list[DeploymentHealthCheck] = Field(default_factory=list)
    rollback: RollbackRecord | None = None
    evidence_manifest: list[dict[str, Any]] = Field(default_factory=list)
    logs: list[str] = Field(default_factory=list)
    status_detail: str = ""
