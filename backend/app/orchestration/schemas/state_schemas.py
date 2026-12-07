"""Structured state schemas for AgnoGuard LangGraph orchestration.

All models enforce strict field validation (extra='forbid') and provide deterministic serialization.
Never store secrets or unredacted credentials in these schemas.
"""

from datetime import UTC, datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

CheckStatus = Literal[
    "planned",
    "running",
    "done",
    "failed",
    "blocked",
    "skipped",
    "waiting",
    "cancelled",
]

CheckOutcome = Literal["passed", "not-passed", "not-run"]

AgentLifecycleStatus = Literal[
    "idle",
    "running",
    "completed",
    "failed",
    "retrying",
    "blocked",
]

SandboxStatus = Literal[
    "not_started",
    "building",
    "sandbox_build_failed",
    "ready_for_probes",
    "probing",
    "sandbox_health_failed",
    "ready",
    "tearing_down",
    "terminated",
]

VulnerabilityDbStatus = Literal[
    "offline_cached",
    "sync_requested",
    "syncing",
    "updated",
    "sync_failed",
]

SeverityLevel = Literal["critical", "high", "medium", "low", "info"]

ExecutionMode = Literal[
    "real_execution",
    "mock_execution",
    "skipped",
    "failed",
    "blocked",
]


class CheckStateRecord(BaseModel):
    """Where an individual assessment check execution stands.
    
    Identified by a unique check_execution_id (not capability name) to track re-runs.
    """

    model_config = ConfigDict(extra="forbid")

    check_execution_id: str = Field(
        ...,
        description="Unique check execution identifier, e.g. chk_01HXYZ...",
    )
    capability: str = Field(
        ...,
        description="Assessment capability, e.g. static_analysis, unit_test, zap_dast",
    )
    subgraph: Literal["qa", "security", "devops", "orchestrator"] = Field(
        ...,
        description="Responsible subgraph organization",
    )
    status: CheckStatus = "planned"
    execution_mode: ExecutionMode = "real_execution"
    run_id: str | None = None
    outcome: CheckOutcome | None = None
    needs_approval: bool = False
    detail: str | None = None
    retry_count: int = 0
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error: str | None = None


class AgentExecutionRecord(BaseModel):
    """Execution history record for an agent lifecycle invocation.
    
    Keyed by unique execution_id to preserve complete agent execution history.
    """

    model_config = ConfigDict(extra="forbid")

    execution_id: str = Field(
        ...,
        description="Unique execution ID, e.g. exec_qa_lead_01H...",
    )
    agent_id: str = Field(
        ...,
        description="Identifies the agent role, e.g. qa_lead, security_lead, devops_lead",
    )
    subgraph: Literal["qa", "security", "devops", "orchestrator"]
    lifecycle_status: AgentLifecycleStatus = "idle"
    execution_mode: ExecutionMode = "real_execution"
    retry_count: int = 0
    max_retries: int = 3
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    error: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)


class SandboxStateRecord(BaseModel):
    """Sandbox environment state with explicit separation of build and health probe failures."""

    model_config = ConfigDict(extra="forbid")

    status: SandboxStatus = "not_started"
    container_id: str | None = None
    target_url: str | None = None
    network_name: str | None = None
    build_logs: str | None = None
    probe_failures: list[str] = Field(default_factory=list)
    error: str | None = None
    created_at: datetime | None = None
    ready_at: datetime | None = None


class TestingBoundsRecord(BaseModel):
    """Enforced security and operational bounds for active tools (e.g. ZAP, Locust)."""

    __test__ = False  # Prevent pytest from treating this model as a test case
    model_config = ConfigDict(extra="forbid")

    allowed_hosts: list[str] = Field(
        default_factory=lambda: ["127.0.0.1", "localhost"],
        description="Whitelisted hostnames or IPs for traffic emission",
    )
    max_rps: int = Field(
        default=50,
        ge=1,
        le=500,
        description="Strict maximum requests-per-second limit",
    )
    max_concurrency: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum parallel connections / simulated users",
    )
    max_duration_seconds: int = Field(
        default=300,
        ge=10,
        le=1800,
        description="Maximum execution timeout in seconds",
    )
    allowed_paths: list[str] = Field(
        default_factory=lambda: ["/.*"],
        description="Regex patterns for allowed test paths",
    )
    disallowed_paths: list[str] = Field(
        default_factory=lambda: ["/admin/.*", "/internal/.*"],
        description="Regex patterns explicitly forbidden from automated testing",
    )
    allow_active_attacks: bool = Field(
        default=False,
        description="If False, only passive scanning / read-only test traffic is authorized",
    )
    zap_spider_max_depth: int = Field(
        default=3,
        ge=1,
        le=10,
        description="Spider crawl depth limit for ZAP",
    )


class VulnerabilityDbRecord(BaseModel):
    """Tracks offline scanner vulnerability databases separately from live sync updates."""

    model_config = ConfigDict(extra="forbid")

    database_name: str = Field(
        ...,
        description="Name of the vulnerability DB, e.g. trivy-db, osv-db",
    )
    status: VulnerabilityDbStatus = "offline_cached"
    cached_version: str | None = None
    last_sync_at: datetime | None = None
    sync_allowed: bool = Field(
        default=False,
        description="Requires controlled authorization before outbound sync",
    )
    error: str | None = None


class EvidenceProvenanceRecord(BaseModel):
    """Immutable evidence provenance metadata with SHA-256 verification and collision detection."""

    model_config = ConfigDict(extra="forbid")

    artifact_id: str = Field(
        ...,
        description="Unique identifier for the evidence artifact",
    )
    source_agent: str = Field(
        ...,
        description="Agent or tool producing the artifact",
    )
    source_check_id: str | None = None
    execution_mode: ExecutionMode = "real_execution"
    sha256: str = Field(
        ...,
        pattern=r"^[a-fA-F0-9]{64}$",
        description="SHA-256 digest of the artifact payload",
    )
    size_bytes: int = Field(..., ge=0)
    content_type: str = Field(default="application/json")
    storage_path: str = Field(...)
    metadata: dict[str, Any] = Field(default_factory=dict)
    collected_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ApprovalRequestRecord(BaseModel):
    """Approval request bound to an exact action and subject params hash."""

    model_config = ConfigDict(extra="forbid")

    approval_id: str = Field(...)
    action: str = Field(...)
    subject: dict[str, Any] = Field(default_factory=dict)
    params_hash: str = Field(
        ...,
        description="SHA-256 over exact action + subject + assessment_id + product_id + expiry",
    )
    status: Literal["pending", "approved", "rejected", "expired"] = "pending"
    requested_by: str = Field(...)
    decided_by: str | None = None
    decision_signature: str | None = None
    decided_at: datetime | None = None
    expires_at: datetime = Field(...)
    rejection_reason: str | None = None


class FindingRecord(BaseModel):
    """Standardized finding from QA, security, or DevOps evaluation."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str = Field(...)
    source: str = Field(..., description="Tool or agent source, e.g. semgrep, zap, locust")
    severity: SeverityLevel
    title: str = Field(..., max_length=200)
    description: str = Field(..., max_length=2000)
    fingerprint: str = Field(
        ...,
        description="Deterministic hash for deduplicating identical findings across runs",
    )
    location: dict[str, Any] | None = None
    cve_id: str | None = None
    cwe_id: str | None = None
    evidence_artifact_id: str | None = None


class CollaborationHandoffRecord(BaseModel):
    """Structured record of a cross-organization agent handoff with bounded hop counter."""

    model_config = ConfigDict(extra="forbid")

    handoff_id: str = Field(..., description="Unique handoff ID, e.g. hnd_01...")
    correlation_id: str = Field(..., description="Trace correlation identifier")
    source_organization: Literal["qa", "security", "devops", "orchestrator"]
    target_organization: Literal["qa", "security", "devops", "orchestrator"]
    trigger_reason: str = Field(..., max_length=1000)
    evidence_refs: list[str] = Field(default_factory=list)
    handoff_counter: int = Field(ge=1, le=5, description="Hop counter, bounded to 5 max")
    status: Literal["pending", "completed", "rejected"] = "pending"
    response_summary: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RemediationRecommendationRecord(BaseModel):
    """Grounded remediation recommendation for a security, QA, or DevOps finding."""

    model_config = ConfigDict(extra="forbid")

    recommendation_id: str = Field(..., description="Unique recommendation ID, e.g. rem_01...")
    target_finding_id: str = Field(...)
    target_finding_fingerprint: str = Field(...)
    root_cause_explanation: str = Field(..., max_length=2000)
    suggested_patch_or_fix: str = Field(..., max_length=4000)
    affected_files: list[str] = Field(default_factory=list)
    verification_instructions: str = Field(..., max_length=1000)
    potential_side_effects: str = Field(default="None anticipated", max_length=1000)
    confidence_score: float = Field(ge=0.0, le=1.0, default=0.85)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

