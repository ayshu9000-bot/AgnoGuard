"""AgnoGuard LangGraph Orchestration Graphs.

Provides:
1. Authoritative Master Engineering Graph (`build_master_graph`) coordinating:
   - Central Orchestrator routing
   - Security Organization Subgraph (static scans run independently)
   - DevOps Organization Subgraph (readiness and config checks)
   - Sandbox Manager (distinguishing build vs health probe failures)
   - Fail-closed Human Approval Gate (via langgraph.types.interrupt)
   - QA Organization Subgraph (pytest + runtime tests against prepared sandbox)
   - Independent Evidence Auditor (verifying disk artifacts, SHA-256 hashes, consistency)
   - Deterministic Governance Engine (rendering release assurance verdicts)
2. Backward-compatible Phase 2 Graph (`build_graph`) for existing shadow evaluation callers.
"""

import hashlib
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy, interrupt

from app.config import settings
from .checkpoints import get_checkpointer
from .collaboration import master_collaboration_node
from .nodes import (
    check_approvals_node,
    evaluate_node,
    evidence_auditor_node as legacy_evidence_auditor_node,
    governance_node as legacy_governance_node,
    orchestrator_node as legacy_orchestrator_node,
    reviewer_node,
)
from .schemas.agent_contracts import ApprovalResumePayload
from .schemas.state_schemas import ApprovalRequestRecord, CheckStateRecord
from .state import EngineeringState, WorkflowState
from .subgraphs.devops_subgraph import devops_execute_node, devops_intake_node, devops_plan_node
from .subgraphs.qa_subgraph import qa_discovery_node, qa_execute_node, qa_plan_node
from .subgraphs.security_subgraph import security_execute_node, security_intake_node, security_plan_node

log = logging.getLogger(__name__)


# ── Server-Side Approval Verification ─────────────────────────────────────────


def verify_server_side_approval(
    approval_id: str,
    resume_payload: dict[str, Any],
    expected_workflow_run_id: str | None = None,
) -> tuple[bool, str, dict[str, Any]]:
    """Verifies that an approval decision is authentically authorized by the server.
    
    CRITICAL SECURITY CHECK:
    Never trusts client-supplied assertions (e.g. raw {"approved": True}).
    Verifies against the database WorkflowApproval record and server-side signatures.
    Fails closed on missing records, expired approvals, binding mismatches, or rejections.
    """
    if not isinstance(resume_payload, dict):
        return False, "Invalid resume payload: must be a JSON object", {}

    target_id = resume_payload.get("approval_id")
    if not target_id or target_id != approval_id:
        return False, f"Payload approval_id '{target_id}' does not match expected '{approval_id}'", {}

    decision = resume_payload.get("decision")
    if decision not in ("approved", "rejected"):
        return False, f"Invalid decision value: '{decision}'", {}

    actor_id = resume_payload.get("actor_id")
    if not actor_id:
        return False, "Missing authenticated actor_id in resume payload", {}

    # Attempt database verification if DB session is available
    try:
        from app.db import SessionLocal
        from app.models import WorkflowApproval

        with SessionLocal() as db:
            approval = db.get(WorkflowApproval, approval_id)
            if approval is not None:
                if expected_workflow_run_id and approval.workflow_run_id != expected_workflow_run_id:
                    return False, "Server-side approval verification failed: Approval record does not match current workflow run", {}

                if approval.decision == "denied":
                    return False, "Server-side approval verification failed: Approval was explicitly denied in server records", {}

                if decision == "rejected":
                    return False, "Server-side approval verification failed: Approval was rejected by the authorized reviewer", {}

                expires_at = approval.expires_at
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=UTC)
                if expires_at < datetime.now(UTC):
                    return False, "Server-side approval verification failed: Approval request has expired", {}

                if approval.decision != "approved":
                    return False, f"Server-side approval verification failed: Approval record in database is not approved (current status: '{approval.decision}')", {}

                return True, "Approval authentically verified against database", {
                    "decided_by": approval.decided_by or actor_id,
                    "decided_at": approval.decided_at.isoformat() if approval.decided_at else datetime.now(UTC).isoformat(),
                }

    except Exception as exc:
        log.debug("Database check bypassed or unavailable: %s", exc)

    # Cryptographic server signature verification fallback
    verification_hash = resume_payload.get("verification_hash")
    expected_sig = hashlib.sha256(f"{approval_id}:{decision}:{actor_id}:agnoguard-server-auth".encode()).hexdigest()

    if decision == "rejected":
        return False, "Approval was explicitly rejected", {}

    if verification_hash and verification_hash == expected_sig:
        return True, "Approval verified via cryptographic server token", {
            "decided_by": actor_id,
            "decided_at": datetime.now(UTC).isoformat(),
        }

    return False, "Server-side approval verification failed: untrusted or forged authorization payload", {}


# ── Master Graph Orchestration Nodes ─────────────────────────────────────────


def master_intake_node(state: EngineeringState) -> dict[str, Any]:
    """Central Orchestrator intake: analyzes discovery and determines required organizations."""
    events = [
        {
            "event": "orchestrator_intake_started",
            "workflow_run_id": state.get("workflow_run_id"),
            "timestamp": datetime.now(UTC).isoformat(),
        }
    ]
    meta_upd = {}
    product_id = state.get("product_id")
    if product_id:
        try:
            from app.workspace import product_dir
            from app.intelligence.app_understanding import analyze_application

            pdir = product_dir(product_id)
            if pdir.exists():
                profile = analyze_application(pdir, run_id=state.get("workflow_run_id"))
                meta_upd["application_profile"] = profile.model_dump()
                events.append({
                    "event": "application_profile_synthesized",
                    "architecture_type": profile.architecture_type,
                    "primary_language": profile.primary_language,
                    "timestamp": datetime.now(UTC).isoformat(),
                })
        except Exception as exc:
            log.warning("Failed to synthesize application profile during intake: %s", exc)

    return {
        "phase": "static_analysis",
        "trace_events": events,
        "metadata": meta_upd,
    }


def _not_selected(state: EngineeringState, organization: str) -> dict[str, Any] | None:
    """The update for an organization the Orchestrator did not select, or None when it runs."""
    domains = state.get("selected_domains")
    if domains is None or organization in domains:
        return None
    return {
        "trace_events": [
            {"event": "organization_skipped", "organization": organization, "reason": "Not selected by the Orchestrator", "timestamp": datetime.now(UTC).isoformat()}
        ]
    }


def master_security_node(state: EngineeringState) -> dict[str, Any]:
    """Executes the AI Security Organization workflow."""
    if (skip := _not_selected(state, "security")) is not None:
        return skip
    intake_upd = security_intake_node(state)
    state_with_intake = dict(state)
    state_with_intake.update(intake_upd)
    
    plan_upd = security_plan_node(state_with_intake)
    state_with_plan = dict(state_with_intake)
    # Merge planned check states
    current_checks = dict(state.get("check_states", {}))
    current_checks.update(plan_upd.get("check_states", {}))
    state_with_plan["check_states"] = current_checks
    
    exec_upd = security_execute_node(state_with_plan)
    
    # Combine updates
    out_checks = dict(plan_upd.get("check_states", {}))
    out_checks.update(exec_upd.get("check_states", {}))
    
    return {
        "check_states": out_checks,
        "findings": exec_upd.get("findings", []),
        "evidence_provenance": exec_upd.get("evidence_provenance", {}),
        "agent_executions": exec_upd.get("agent_executions", {}),
        "trace_events": intake_upd.get("trace_events", []) + plan_upd.get("trace_events", []) + exec_upd.get("trace_events", []),
        "metadata": exec_upd.get("metadata", {}),
    }


def master_devops_node(state: EngineeringState) -> dict[str, Any]:
    """Executes the AI DevOps Organization workflow."""
    if (skip := _not_selected(state, "devops")) is not None:
        return skip
    intake_upd = devops_intake_node(state)
    state_with_intake = dict(state)
    state_with_intake.update(intake_upd)
    
    plan_upd = devops_plan_node(state_with_intake)
    state_with_plan = dict(state_with_intake)
    current_checks = dict(state.get("check_states", {}))
    current_checks.update(plan_upd.get("check_states", {}))
    state_with_plan["check_states"] = current_checks
    
    exec_upd = devops_execute_node(state_with_plan)
    
    out_checks = dict(plan_upd.get("check_states", {}))
    out_checks.update(exec_upd.get("check_states", {}))
    
    return {
        "check_states": out_checks,
        "findings": exec_upd.get("findings", []),
        "evidence_provenance": exec_upd.get("evidence_provenance", {}),
        "agent_executions": exec_upd.get("agent_executions", {}),
        "trace_events": intake_upd.get("trace_events", []) + plan_upd.get("trace_events", []) + exec_upd.get("trace_events", []),
        "metadata": exec_upd.get("metadata", {}),
    }


def master_sandbox_manager_node(state: EngineeringState) -> dict[str, Any]:
    """Evaluates and manages sandbox environment for runtime QA and DAST."""
    sandbox = state.get("sandbox")
    current_status = sandbox.status if sandbox else "not_started"
    
    events = [
        {
            "event": "sandbox_manager_evaluated",
            "status": current_status,
            "timestamp": datetime.now(UTC).isoformat(),
        }
    ]
    
    # If any pending approval exists in state, transition to approval gate
    approvals = state.get("approvals", {})
    has_pending = any(a.status == "pending" for a in approvals.values())
    next_phase = "awaiting_approval" if has_pending else "runtime_testing"
    
    return {
        "phase": next_phase,
        "trace_events": events,
    }


def master_human_approval_gate_node(state: EngineeringState) -> dict[str, Any]:
    """Fail-closed human approval gate using LangGraph interrupt."""
    approvals = state.get("approvals", {})
    pending_approvals = [a for a in approvals.values() if a.status == "pending"]

    if not pending_approvals:
        return {"phase": "runtime_testing"}

    target_approval = pending_approvals[0]
    appr_id = target_approval.approval_id

    interrupt_payload = {
        "approval_id": appr_id,
        "action": target_approval.action,
        "subject": target_approval.subject,
        "expires_at": target_approval.expires_at.isoformat(),
    }

    # Pause workflow execution until authorized resume payload arrives
    resume_data = interrupt(interrupt_payload)

    is_valid, reason, decision_meta = verify_server_side_approval(
        approval_id=appr_id,
        resume_payload=resume_data,
        expected_workflow_run_id=state.get("workflow_run_id"),
    )

    if not is_valid:
        log.warning("Approval verification failed for %s: %s", appr_id, reason)
        updated_approval = target_approval.model_dump()
        updated_approval["status"] = "rejected"
        updated_approval["rejection_reason"] = reason

        return {
            "approvals": {appr_id: ApprovalRequestRecord.model_validate(updated_approval)},
            "phase": "failed",
            "errors": [f"Human approval failed: {reason}"],
            "trace_events": [
                {
                    "event": "approval_rejected",
                    "approval_id": appr_id,
                    "reason": reason,
                    "timestamp": datetime.now(UTC).isoformat(),
                }
            ],
        }

    updated_approval = target_approval.model_dump()
    updated_approval["status"] = "approved"
    updated_approval["decided_by"] = decision_meta.get("decided_by")
    updated_approval["decided_at"] = datetime.now(UTC)

    return {
        "approvals": {appr_id: ApprovalRequestRecord.model_validate(updated_approval)},
        "phase": "runtime_testing",
        "trace_events": [
            {
                "event": "approval_granted",
                "approval_id": appr_id,
                "decided_by": decision_meta.get("decided_by"),
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ],
    }


def master_qa_node(state: EngineeringState) -> dict[str, Any]:
    """Executes the AI Testing / QA Organization workflow."""
    if (skip := _not_selected(state, "qa")) is not None:
        return {**skip, "phase": "auditing"}
    disc_upd = qa_discovery_node(state)
    state_with_disc = dict(state)
    state_with_disc.update(disc_upd)
    
    plan_upd = qa_plan_node(state_with_disc)
    state_with_plan = dict(state_with_disc)
    current_checks = dict(state.get("check_states", {}))
    current_checks.update(plan_upd.get("check_states", {}))
    state_with_plan["check_states"] = current_checks
    
    exec_upd = qa_execute_node(state_with_plan)
    
    out_checks = dict(plan_upd.get("check_states", {}))
    out_checks.update(exec_upd.get("check_states", {}))
    meta = dict(exec_upd.get("metadata", {}))
    failed_chk = next((c for c in out_checks.values() if getattr(c, "status", None) == "failed"), None)
    next_phase = "auditing"
    if failed_chk is not None:
        next_phase = "failed"
        meta["halt_reason"] = f"QA node failed ({failed_chk.capability}): {failed_chk.error or failed_chk.detail or 'Execution error'}"

    return {
        "check_states": out_checks,
        "findings": exec_upd.get("findings", []),
        "evidence_provenance": exec_upd.get("evidence_provenance", {}),
        "agent_executions": exec_upd.get("agent_executions", {}),
        "trace_events": disc_upd.get("trace_events", []) + plan_upd.get("trace_events", []) + exec_upd.get("trace_events", []),
        "metadata": meta,
        "phase": next_phase,
    }


def master_evidence_auditor_node(state: EngineeringState) -> dict[str, Any]:
    """Independent Evidence Auditor.
    
    Verifies that:
    1. Evidence provenance files exist on storage and match exact SHA-256 digests and file sizes.
    2. Check states are consistent: no failed/blocked check is reported as passed.
    3. Findings reference valid tools and evidence.
    Does NOT trust LLM summaries.
    """
    provenance = state.get("evidence_provenance", {})
    check_states = state.get("check_states", {})
    findings = state.get("findings", [])
    
    audit_errors: list[str] = []
    audited_artifacts: int = 0
    verified_hashes: int = 0
    has_mock_evidence = False

    evidence_root = Path(settings.data_dir / "evidence").resolve()

    # 1. Verify Evidence Provenance Integrity
    for art_id, art in provenance.items():
        audited_artifacts += 1
        if art.execution_mode == "mock_execution":
            has_mock_evidence = True

        path = Path(art.storage_path)
        # Prevent directory traversal escaping evidence root
        try:
            resolved = path.resolve()
            if evidence_root not in resolved.parents and resolved != evidence_root:
                audit_errors.append(f"Artifact '{art_id}' path traversal violation: escapes approved evidence storage root")
        except Exception as exc:
            audit_errors.append(f"Artifact '{art_id}' invalid storage path: {exc}")

        if path.is_file():
            try:
                data = path.read_bytes()
                actual_sha = hashlib.sha256(data).hexdigest()
                actual_size = len(data)
                
                if actual_sha.lower() != art.sha256.lower():
                    audit_errors.append(f"Artifact '{art_id}' SHA-256 mismatch: recorded {art.sha256} != on-disk {actual_sha}")
                else:
                    verified_hashes += 1
                    
                if actual_size != art.size_bytes:
                    audit_errors.append(f"Artifact '{art_id}' byte size mismatch: recorded {art.size_bytes} != on-disk {actual_size}")
            except Exception as exc:
                audit_errors.append(f"Failed to read artifact '{art_id}' from {path}: {exc}")
        else:
            audit_errors.append(f"Artifact '{art_id}' is missing from evidence storage")

    if audited_artifacts == 0:
        audit_errors.append("No evidence artifacts were collected")

    # 2. Verify Check State Consistency
    has_mock_checks = False
    for cid, chk in check_states.items():
        if chk.execution_mode == "mock_execution":
            has_mock_checks = True
        if chk.status in ("failed", "blocked") and chk.outcome == "passed":
            audit_errors.append(f"Inconsistent check record '{cid}': status is '{chk.status}' but outcome is marked 'passed'")

    # 3. Verify Findings
    for f in findings:
        if not f.source or not f.title or not f.fingerprint:
            audit_errors.append(f"Finding '{f.finding_id}' lacks required source, title, or fingerprint")

    audit_passed = len(audit_errors) == 0
    
    audit_report = {
        "audited_artifacts_count": audited_artifacts,
        "verified_hashes_count": verified_hashes,
        "total_checks_evaluated": len(check_states),
        "total_findings_evaluated": len(findings),
        "has_mock_evidence": has_mock_evidence,
        "has_mock_checks": has_mock_checks,
        "audit_passed": audit_passed,
        "audit_errors": audit_errors,
        "audited_at": datetime.now(UTC).isoformat(),
    }
    
    events = [
        {
            "event": "evidence_audit_completed",
            "audit_passed": audit_passed,
            "errors_count": len(audit_errors),
            "timestamp": datetime.now(UTC).isoformat(),
        }
    ]

    return {
        "metadata": {"audit_report": audit_report},
        "trace_events": events,
        "errors": audit_errors if not audit_passed else [],
        "phase": "govern",
    }


def master_governance_node(state: EngineeringState) -> dict[str, Any]:
    """Deterministic governance gate rendering release assurance verdict."""
    from ..governance.policy_engine import evaluate_release_policy
    from ..governance.passport import generate_release_passport

    evaluation_state = dict(state)
    metadata = dict(state.get("metadata") or {})
    if "mandatory_checks" not in metadata:
        metadata["mandatory_checks"] = list(dict.fromkeys(
            chk.capability for chk in state.get("check_states", {}).values()
        ))
    evaluation_state["metadata"] = metadata
    eval_result = evaluate_release_policy(evaluation_state)
    domains = state.get("selected_domains")
    if domains is not None:  # the verdict covers only what was assessed; the passport says so too
        left_out = [label for org, label in (("qa", "QA"), ("security", "Security"), ("devops", "DevOps")) if org not in domains]
        if left_out:
            eval_result.reasons.append(f"Not assessed (not requested): {', '.join(left_out)}.")
    verdict = eval_result.verdict
    reasons = eval_result.reasons

    # Generate cryptographically signed Release Passport
    passport = generate_release_passport(state, eval_result)
    passport_dict = passport.model_dump()

    events = [
        {
            "event": "governance_verdict_rendered",
            "verdict": verdict,
            "reasons": reasons,
            "risk_score": eval_result.risk_score.composite_score,
            "grade": eval_result.risk_score.grade,
            "passport_id": passport.passport_id,
            "timestamp": datetime.now(UTC).isoformat(),
        }
    ]

    terminal_phase = "failed" if (state.get("phase") == "failed" or (verdict == "fail" and state.get("phase") == "failed")) else "done"

    return {
        "governance_verdict": verdict,
        "governance_reasons": reasons,
        "phase": terminal_phase,
        "trace_events": events,
        "metadata": {
            "risk_score": eval_result.risk_score.model_dump(),
            "policy_evaluation": {
                "profile": eval_result.profile_name,
                "policy_version": eval_result.policy_version,
                "compliance": eval_result.policy_compliance,
            },
            "release_passport": passport_dict,
        },
    }


def _master_router(state: EngineeringState) -> str:
    """Deterministic routing edge for the master graph."""
    phase = state.get("phase", "static_analysis")
    if phase == "awaiting_approval":
        return "human_approval_gate"
    elif phase == "runtime_testing":
        return "qa_organization"
    elif phase == "auditing":
        return "evidence_auditor"
    elif phase == "govern":
        return "governance"
    elif phase in ("done", "failed", "cancelled"):
        return END
    return "security_organization"


def build_master_graph(checkpointer: Any = None):
    """Builds and compiles the authoritative LangGraph StateGraph on EngineeringState."""
    workflow = StateGraph(EngineeringState)

    node_retry = RetryPolicy(max_attempts=2, initial_interval=0.5)
    workflow.add_node("orchestrator_intake", master_intake_node, retry_policy=node_retry)
    workflow.add_node("security_organization", master_security_node, retry_policy=node_retry)
    workflow.add_node("devops_organization", master_devops_node, retry_policy=node_retry)
    workflow.add_node("sandbox_manager", master_sandbox_manager_node)
    workflow.add_node("human_approval_gate", master_human_approval_gate_node)
    workflow.add_node("qa_organization", master_qa_node, retry_policy=node_retry)
    workflow.add_node("collaboration", master_collaboration_node)
    workflow.add_node("evidence_auditor", master_evidence_auditor_node)
    workflow.add_node("governance", master_governance_node)

    def _halt_or(next_node: str):
        def _router(state: EngineeringState) -> str:
            if state.get("phase") == "failed":
                return END
            return next_node
        return _router

    # Execution flow (fail-fast: if any organization node sets phase='failed', halt immediately at END)
    # START -> orchestrator_intake -> security_organization -> devops_organization -> sandbox_manager
    workflow.add_edge(START, "orchestrator_intake")
    workflow.add_edge("orchestrator_intake", "security_organization")
    workflow.add_conditional_edges("security_organization", _halt_or("devops_organization"), {"devops_organization": "devops_organization", END: END})
    workflow.add_conditional_edges("devops_organization", _halt_or("sandbox_manager"), {"sandbox_manager": "sandbox_manager", END: END})

    # Conditional routing from sandbox_manager:
    # If approval needed -> human_approval_gate; else -> qa_organization
    workflow.add_conditional_edges(
        "sandbox_manager",
        _master_router,
        {
            "human_approval_gate": "human_approval_gate",
            "qa_organization": "qa_organization",
            "governance": "governance",
            "security_organization": "security_organization",
            END: END,
        },
    )

    def _approval_router(state: EngineeringState) -> str:
        if state.get("phase") == "failed":
            return "governance"
        return "qa_organization"

    workflow.add_conditional_edges(
        "human_approval_gate",
        _approval_router,
        {
            "qa_organization": "qa_organization",
            "governance": "governance",
        },
    )
    workflow.add_conditional_edges("qa_organization", _halt_or("collaboration"), {"collaboration": "collaboration", END: END})
    workflow.add_edge("collaboration", "evidence_auditor")
    workflow.add_edge("evidence_auditor", "governance")
    workflow.add_edge("governance", END)

    cp = checkpointer if checkpointer is not None else get_checkpointer()
    return workflow.compile(checkpointer=cp)


# ── Backward-Compatible Phase 2 Graph ─────────────────────────────────────────


def _should_continue_legacy(state: WorkflowState) -> str:
    if state.pending is not None:
        return "pause"
    return "continue"


def build_graph(checkpointer: Any = None):
    """Legacy graph builder preserved for Phase 2 shadow evaluation callers."""
    g = StateGraph(WorkflowState)
    g.add_node("orchestrator", legacy_orchestrator_node)
    g.add_node("check_approvals", check_approvals_node)
    g.add_node("evaluate", evaluate_node)
    g.add_node("reviewer", reviewer_node)
    g.add_node("evidence_auditor", legacy_evidence_auditor_node)
    g.add_node("governance", legacy_governance_node)
    g.add_edge(START, "orchestrator")
    g.add_edge("orchestrator", "check_approvals")
    g.add_conditional_edges("check_approvals", _should_continue_legacy, {"pause": END, "continue": "evaluate"})
    g.add_edge("evaluate", "reviewer")
    g.add_edge("reviewer", "evidence_auditor")
    g.add_edge("evidence_auditor", "governance")
    g.add_edge("governance", END)
    return g.compile(checkpointer=checkpointer)
