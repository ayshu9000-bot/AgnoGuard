"""Workflow orchestration: the LangGraph control plane for multi-agent assessments.

LangGraph decides what happens next; AgnoGuard's job queue and AgentRuntime do it. Graph state
carries IDs, enums and references only — never secrets or raw payloads. `shadow` mode evaluates
without executing anything; `langgraph` mode is per-assessment opt-in.
"""

from .checkpoints import get_checkpointer
from .graph import build_graph, build_master_graph
from .reducers import (
    EvidenceCollisionError,
    ReducerUpdateError,
    append_trace_events,
    append_unique_strings,
    merge_agent_executions,
    merge_approvals,
    merge_check_states,
    merge_evidence_provenance,
    merge_findings,
)
from .schemas import (
    AgentExecutionRecord,
    ApprovalRequestRecord,
    ApprovalResumePayload,
    CheckOutcome,
    CheckStateRecord,
    CheckStatus,
    DevOpsLeadAnalysisInput,
    DevOpsLeadAnalysisOutput,
    EvidenceProvenanceRecord,
    FindingRecord,
    OrchestratorDecisionInput,
    OrchestratorDecisionOutput,
    QALeadAnalysisInput,
    QALeadAnalysisOutput,
    SandboxStateRecord,
    SandboxStatus,
    SecurityLeadAnalysisInput,
    SecurityLeadAnalysisOutput,
    TestingBoundsRecord,
    VulnerabilityDbRecord,
    VulnerabilityDbStatus,
)
from .state import (
    CheckState,
    EngineeringState,
    PendingRef,
    Phase,
    WorkflowState,
    create_initial_engineering_state,
)

__all__ = [
    "build_graph",
    "build_master_graph",
    "get_checkpointer",
    "EngineeringState",
    "create_initial_engineering_state",
    "WorkflowState",
    "CheckState",
    "PendingRef",
    "Phase",
    "merge_check_states",
    "merge_agent_executions",
    "merge_evidence_provenance",
    "merge_findings",
    "merge_approvals",
    "append_trace_events",
    "append_unique_strings",
    "EvidenceCollisionError",
    "ReducerUpdateError",
    "CheckStatus",
    "CheckOutcome",
    "CheckStateRecord",
    "AgentExecutionRecord",
    "SandboxStatus",
    "SandboxStateRecord",
    "TestingBoundsRecord",
    "VulnerabilityDbStatus",
    "VulnerabilityDbRecord",
    "EvidenceProvenanceRecord",
    "ApprovalRequestRecord",
    "FindingRecord",
    "QALeadAnalysisInput",
    "QALeadAnalysisOutput",
    "SecurityLeadAnalysisInput",
    "SecurityLeadAnalysisOutput",
    "DevOpsLeadAnalysisInput",
    "DevOpsLeadAnalysisOutput",
    "OrchestratorDecisionInput",
    "OrchestratorDecisionOutput",
    "ApprovalResumePayload",
]
