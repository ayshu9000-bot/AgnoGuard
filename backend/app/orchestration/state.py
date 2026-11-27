"""Shared, validated workflow state for AgnoGuard orchestration.

Defines:
1. Canonical EngineeringState (TypedDict with LangGraph reducers)
2. Validated create_initial_engineering_state factory
3. Backward-compatible WorkflowState and CheckState models for existing Phase 2/shadow callers.
"""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..testing.redact import redact
from .reducers import (
    append_collaboration_handoffs,
    append_remediation_recommendations,
    append_trace_events,
    append_unique_strings,
    merge_agent_executions,
    merge_approvals,
    merge_check_states,
    merge_evidence_provenance,
    merge_findings,
)
from .schemas.state_schemas import (
    AgentExecutionRecord,
    ApprovalRequestRecord,
    CheckOutcome,
    CheckStateRecord,
    CheckStatus,
    CollaborationHandoffRecord,
    EvidenceProvenanceRecord,
    FindingRecord,
    RemediationRecommendationRecord,
    SandboxStateRecord,
    TestingBoundsRecord,
    VulnerabilityDbRecord,
)

MAX_NOTES = 500  # bound on accumulated notes — the checkpoint stays small
MAX_NOTE_CHARS = 500

# plan -> route -> execute -> review -> audit -> govern -> done
# failed / cancelled are terminal and may be reached from any phase.
Phase = Literal[
    "plan",
    "route",
    "sandbox_prep",
    "static_analysis",
    "dynamic_testing",
    "execute",
    "review",
    "audit",
    "govern",
    "done",
    "failed",
    "cancelled",
]
TERMINAL_PHASES = ("done", "failed", "cancelled")


def _append(a: list, b: list) -> list:
    return [*a, *b]


# ── Canonical LangGraph EngineeringState ─────────────────────────────────────


class EngineeringState(TypedDict, total=False):
    """The authoritative shared typed state for the multi-agent LangGraph platform.
    
    Every field returned by any node or subgraph is explicitly declared here.
    Annotated channels use safe reducers for conflict-free parallel updates.
    """

    # Identity and Core Routing
    workflow_run_id: str
    assessment_id: str
    product_id: str
    owner_id: str
    mode: Literal["shadow", "live", "langgraph"]
    execution_mode: Literal["real_execution", "mock_execution", "skipped", "failed", "blocked"]
    phase: str

    # Reducer Channels
    check_states: Annotated[dict[str, CheckStateRecord], merge_check_states]
    agent_executions: Annotated[dict[str, AgentExecutionRecord], merge_agent_executions]
    findings: Annotated[list[FindingRecord], merge_findings]
    evidence_provenance: Annotated[dict[str, EvidenceProvenanceRecord], merge_evidence_provenance]
    approvals: Annotated[dict[str, ApprovalRequestRecord], merge_approvals]
    collaboration_handoffs: Annotated[list[CollaborationHandoffRecord], append_collaboration_handoffs]
    remediation_recommendations: Annotated[list[RemediationRecommendationRecord], append_remediation_recommendations]

    # Subsystems State
    sandbox: SandboxStateRecord
    testing_bounds: TestingBoundsRecord
    vulnerability_db: VulnerabilityDbRecord

    # Governance and Diagnostics
    governance_verdict: Literal["pass", "fail", "inconclusive"] | None
    governance_reasons: Annotated[list[str], append_unique_strings]
    trace_events: Annotated[list[dict[str, Any]], append_trace_events]
    errors: Annotated[list[str], append_unique_strings]
    metadata: dict[str, Any]
    # Organizations the Orchestrator selected (qa | security | devops). Missing: all of them run.
    selected_domains: list[str]

    # Legacy compatibility fields for Phase 2 nodes & bridge
    intents: Annotated[list[dict[str, Any]], _append]
    agent_run_ids: dict[str, str]
    pending: Any | None
    iterations: int
    evidence_refs: Annotated[list[str], _append]
    notes: Annotated[list[str], _append]
    preview_verdict: Literal["pass", "fail", "inconclusive"] | None
    preview_reasons: Annotated[list[str], _append]
    error: str | None


def create_initial_engineering_state(
    workflow_run_id: str,
    assessment_id: str,
    product_id: str,
    owner_id: str,
    mode: Literal["shadow", "live", "langgraph"] = "shadow",
    execution_mode: Literal["real_execution", "mock_execution", "skipped", "failed", "blocked"] = "real_execution",
    testing_bounds: TestingBoundsRecord | dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> EngineeringState:
    """Validated factory for EngineeringState.
    
    Enforces strict identity presence, safe default sandbox states, offline vulnerability
    database limits, and bounded execution scopes.
    """
    for field_name, val in [
        ("workflow_run_id", workflow_run_id),
        ("assessment_id", assessment_id),
        ("product_id", product_id),
        ("owner_id", owner_id),
    ]:
        if not val or not str(val).strip():
            raise ValueError(f"Field '{field_name}' must be a non-empty string.")

    if testing_bounds is None:
        bounds_record = TestingBoundsRecord()
    elif isinstance(testing_bounds, dict):
        bounds_record = TestingBoundsRecord.model_validate(testing_bounds)
    elif isinstance(testing_bounds, TestingBoundsRecord):
        bounds_record = testing_bounds
    else:
        raise ValueError(f"Invalid testing_bounds type: {type(testing_bounds)}")

    initial_sandbox = SandboxStateRecord(
        status="not_started",
        created_at=datetime.now(UTC),
    )

    initial_vuln_db = VulnerabilityDbRecord(
        database_name="trivy-db",
        status="offline_cached",
        sync_allowed=False,
    )

    state: EngineeringState = {
        "workflow_run_id": workflow_run_id.strip(),
        "assessment_id": assessment_id.strip(),
        "product_id": product_id.strip(),
        "owner_id": owner_id.strip(),
        "mode": mode,
        "execution_mode": execution_mode,
        "phase": "plan",
        "check_states": {},
        "agent_executions": {},
        "findings": [],
        "evidence_provenance": {},
        "approvals": {},
        "collaboration_handoffs": [],
        "remediation_recommendations": [],
        "sandbox": initial_sandbox,
        "testing_bounds": bounds_record,
        "vulnerability_db": initial_vuln_db,
        "governance_verdict": None,
        "governance_reasons": [],
        "trace_events": [
            {
                "event": "state_initialized",
                "workflow_run_id": workflow_run_id.strip(),
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ],
        "errors": [],
        "metadata": dict(metadata or {}),
        # Legacy fields
        "intents": [],
        "agent_run_ids": {},
        "pending": None,
        "iterations": 0,
        "evidence_refs": [],
        "notes": [],
        "preview_verdict": None,
        "preview_reasons": [],
        "error": None,
    }

    return state


# ── Backward Compatible Models ────────────────────────────────────────────────


class CheckState(BaseModel):
    """Where one assessment check stands, as the legacy graph sees it."""

    model_config = ConfigDict(extra="forbid")

    capability: str
    status: CheckStatus = "planned"
    run_id: str | None = None
    outcome: CheckOutcome | None = None
    needs_approval: bool = False
    detail: str | None = None


class PendingRef(BaseModel):
    """What the graph is waiting on while paused (set by interrupt/resume phases)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["approval", "agent_run", "test_run"]
    ref: str


class WorkflowState(BaseModel):
    """Legacy shared state for Phase 2 nodes. Preserved for backward compatibility."""

    model_config = ConfigDict(extra="forbid")

    workflow_run_id: str
    assessment_id: str
    product_id: str
    owner_id: str
    mode: Literal["shadow", "langgraph"] = "shadow"
    phase: Phase = "plan"
    check_states: dict[str, CheckState] = Field(default_factory=dict)
    intents: Annotated[list[dict[str, Any]], _append] = Field(default_factory=list)
    agent_run_ids: dict[str, str] = Field(default_factory=dict)
    approvals: Annotated[list[str], _append] = Field(default_factory=list)
    pending: PendingRef | None = None
    iterations: int = 0
    evidence_refs: Annotated[list[str], _append] = Field(default_factory=list)
    notes: Annotated[list[str], _append] = Field(default_factory=list)
    preview_verdict: Literal["pass", "fail", "inconclusive"] | None = None
    preview_reasons: Annotated[list[str], _append] = Field(default_factory=list)
    error: str | None = Field(default=None, max_length=500)

    @field_validator("notes", mode="after")
    @classmethod
    def _bound_notes(cls, v: list[str]) -> list[str]:
        out = []
        for n in v[-MAX_NOTES:]:
            cleaned = redact(n, MAX_NOTE_CHARS)
            out.append(cleaned if cleaned is not None else "")
        return out
