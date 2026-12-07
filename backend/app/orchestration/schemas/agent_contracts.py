"""Structured I/O contracts for AgnoGuard agents.

All input and output models enforce strict schema boundaries (`extra="forbid"`).
Agents must return data adhering to these contracts; hardcoded mocks and fabricated
tool executions are prohibited.
"""

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

from .state_schemas import (
    CheckStateRecord,
    FindingRecord,
    SeverityLevel,
)


class QALeadAnalysisInput(BaseModel):
    """Input payload provided to the QA Organization Lead."""

    model_config = ConfigDict(extra="forbid")

    assessment_id: str
    product_id: str
    repository_type: Literal["api", "web", "cli", "library"]
    has_openapi_spec: bool = False
    openapi_spec_path: str | None = None
    test_frameworks_detected: list[str] = Field(default_factory=list)
    sandbox_target_url: str | None = None


class QALeadAnalysisOutput(BaseModel):
    """Output plan and evaluation returned by the QA Organization Lead."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(..., max_length=1000)
    planned_checks: list[CheckStateRecord] = Field(default_factory=list)
    recommended_tools: list[str] = Field(default_factory=list)
    risk_assessment: Literal["low", "medium", "high", "critical"] = "low"
    notes: list[str] = Field(default_factory=list)


class SecurityLeadAnalysisInput(BaseModel):
    """Input payload provided to the Security Organization Lead."""

    model_config = ConfigDict(extra="forbid")

    assessment_id: str
    product_id: str
    security_tier: Literal["standard", "elevated", "critical"] = "standard"
    has_sandbox: bool = False
    sandbox_target_url: str | None = None
    vulnerability_db_version: str | None = None
    active_pentest_authorized: bool = False


class SecurityLeadAnalysisOutput(BaseModel):
    """Output plan, scan results, and findings from the Security Organization Lead."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(..., max_length=1000)
    planned_static_checks: list[CheckStateRecord] = Field(default_factory=list)
    planned_dynamic_checks: list[CheckStateRecord] = Field(default_factory=list)
    requires_approval_for_active: bool = False
    findings: list[FindingRecord] = Field(default_factory=list)
    max_severity_found: SeverityLevel | None = None


class DevOpsLeadAnalysisInput(BaseModel):
    """Input payload provided to the DevOps & Operations Lead."""

    model_config = ConfigDict(extra="forbid")

    assessment_id: str
    product_id: str
    dockerfile_detected: bool = False
    compose_detected: bool = False
    target_environment: Literal["ephemeral_sandbox", "staging", "production"] = "ephemeral_sandbox"
    deployment_authorized: bool = False


class DevOpsLeadAnalysisOutput(BaseModel):
    """Output configuration, sandbox requirements, and deployment readiness."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(..., max_length=1000)
    sandbox_required: bool = True
    health_check_endpoint: str = "/health"
    readiness_probes: list[str] = Field(default_factory=list)
    deployment_safe: bool = False
    deployment_blockers: list[str] = Field(default_factory=list)


class OrchestratorDecisionInput(BaseModel):
    """State summary passed to the central Engineering Orchestrator."""

    model_config = ConfigDict(extra="forbid")

    current_phase: str
    completed_checks: int
    pending_checks: int
    failed_checks: int
    has_unapproved_actions: bool = False
    sandbox_status: str
    critical_findings_count: int


class OrchestratorDecisionOutput(BaseModel):
    """Decision produced by the central Engineering Orchestrator."""

    model_config = ConfigDict(extra="forbid")

    next_phase: str
    action: Literal["continue", "pause_for_approval", "abort", "complete"]
    reason: str = Field(..., max_length=500)
    approval_action_needed: str | None = None


class ApprovalResumePayload(BaseModel):
    """Strict contract for graph resume payloads after an approval interrupt.
    
    CRITICAL SECURITY REQUIREMENT:
    Clients cannot unilaterally declare 'approved=True'. The resume payload must supply
    a valid approval_id and server-authenticated proof (or be verified directly against
    the database authorization record).
    """

    model_config = ConfigDict(extra="forbid")

    approval_id: str = Field(..., description="The approval ID matching the interrupt request")
    decision: Literal["approved", "rejected"] = Field(...)
    actor_id: str = Field(..., description="Server-authenticated identity of the approver")
    verification_hash: str = Field(
        ...,
        description="Server-computed verification hash ensuring payload authenticity",
    )
    rejection_reason: str | None = None


class PlannedSubtask(BaseModel):
    """A granular, dependency-linked subtask produced by the Master Orchestrator."""

    model_config = ConfigDict(extra="forbid")

    taskId: str
    title: str
    domain: Literal["qa", "security", "devops", "governance"]
    organization: Literal["qa", "security", "devops", "orchestrator"]
    agentId: str
    agentName: str
    tools: list[str] = Field(default_factory=list)
    dependsOn: list[str] = Field(default_factory=list)
    parallelGroup: int = Field(default=1, ge=1)
    requiresApproval: bool = False
    status: Literal["planned", "blocked", "running", "completed", "skipped"] = "planned"
    eligible: bool = True
    reasoning: str | None = None


class SelectedAgentSummary(BaseModel):
    """A registered agent bound to an execution plan with model and tool capabilities."""

    model_config = ConfigDict(extra="forbid")

    agentId: str
    name: str
    organization: str
    category: str | None = None
    provider: str | None = None
    model: str | None = None
    temperature: float | None = None
    maxTokens: int | None = None
    timeoutS: int | None = None
    tools: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    status: str = "enabled"


class DynamicExecutionPlan(BaseModel):
    """The authoritative, structured execution plan produced by the dynamic Orchestrator."""

    model_config = ConfigDict(extra="forbid")

    taskPrompt: str
    domains: list[Literal["qa", "security", "devops", "governance"]] = Field(default_factory=list)
    tasks: list[PlannedSubtask] = Field(default_factory=list)
    selectedAgents: list[SelectedAgentSummary] = Field(default_factory=list)
    needsApproval: bool = False
    missingPrereqs: list[str] = Field(default_factory=list)
    projectContext: str | None = None
    reasoningSummary: str = ""

