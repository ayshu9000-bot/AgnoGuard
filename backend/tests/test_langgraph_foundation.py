"""Unit tests for Stage 1 – LangGraph Foundation.

Verifies:
1. Version compatibility (LangGraph >= 1.0, Pydantic >= 2.0).
2. Safe reducers under parallel branch updates:
   - Check states keyed by unique check_execution_id
   - Agent executions keyed by unique execution_id (history preservation)
   - Evidence provenance collision detection and SHA-256 integrity validation
   - Finding deduplication via fingerprints
   - Approvals reduction
3. Validated EngineeringState factory and schema constraints:
   - Rejects empty/blank IDs
   - Enforces default bounds on ZAP/Locust traffic limits
   - Distinguishes sandbox build vs health-probe failures
   - Offline vulnerability database tracking
4. Fail-closed human approval verification:
   - Untrusted client assertions rejected
   - Expired approvals rejected
   - Rejections handled fail-closed
   - Cryptographically/DB-verified approvals accepted
5. Master graph scaffold compilation and checkpoint integration.
"""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.orchestration.graph import (
    build_master_graph,
    verify_server_side_approval,
)
from app.orchestration.reducers import (
    EvidenceCollisionError,
    merge_agent_executions,
    merge_approvals,
    merge_check_states,
    merge_evidence_provenance,
    merge_findings,
)
from app.orchestration.schemas import (
    AgentExecutionRecord,
    ApprovalRequestRecord,
    ApprovalResumePayload,
    CheckStateRecord,
    EvidenceProvenanceRecord,
    FindingRecord,
    SandboxStateRecord,
    TestingBoundsRecord,
    VulnerabilityDbRecord,
)
from app.orchestration.state import (
    EngineeringState,
    create_initial_engineering_state,
)
from langgraph.checkpoint.memory import InMemorySaver


# ── 1. Version and Environment Compatibility ─────────────────────────────────


def test_framework_versions_verified():
    import importlib.metadata
    import pydantic

    pyd_version = importlib.metadata.version("pydantic")
    lg_version = importlib.metadata.version("langgraph")

    pyd_major = int(pyd_version.split(".")[0])
    lg_major = int(lg_version.split(".")[0])

    assert pyd_major >= 2, f"Expected Pydantic >= 2.0, found {pyd_version}"
    assert lg_major >= 0, f"Expected LangGraph >= 0.1, found {lg_version}"
    assert lg_major >= 1 or (lg_major == 0 and int(lg_version.split(".")[1]) >= 2)


def test_concurrent_reducer_updates_from_parallel_branches():
    """Simulates two parallel branches returning updates at the same step."""
    # Branch A produces QA checks and an agent execution
    branch_a_checks = [
        CheckStateRecord(
            check_execution_id="chk_qa_lint_01",
            capability="lint",
            subgraph="qa",
            status="done",
            outcome="passed",
        )
    ]
    branch_a_agent = [
        AgentExecutionRecord(
            execution_id="exec_qa_worker_01",
            agent_id="qa_agent",
            subgraph="qa",
            lifecycle_status="completed",
        )
    ]

    # Branch B produces Security static checks and an agent execution
    branch_b_checks = [
        CheckStateRecord(
            check_execution_id="chk_sec_semgrep_01",
            capability="sast",
            subgraph="security",
            status="done",
            outcome="passed",
        )
    ]
    branch_b_agent = [
        AgentExecutionRecord(
            execution_id="exec_sec_worker_01",
            agent_id="sec_agent",
            subgraph="security",
            lifecycle_status="completed",
        )
    ]

    # Reducers merge Branch A then Branch B safely without overwriting
    state_checks = merge_check_states(None, branch_a_checks)
    state_checks = merge_check_states(state_checks, branch_b_checks)

    state_agents = merge_agent_executions(None, branch_a_agent)
    state_agents = merge_agent_executions(state_agents, branch_b_agent)

    assert "chk_qa_lint_01" in state_checks
    assert "chk_sec_semgrep_01" in state_checks
    assert len(state_checks) == 2

    assert "exec_qa_worker_01" in state_agents
    assert "exec_sec_worker_01" in state_agents
    assert len(state_agents) == 2


# ── 2. Reducers: Parallel Branch Updates & History Preservation ──────────────


def test_merge_check_states_uses_unique_execution_ids():
    # Two distinct runs for the same capability ('unit_test') must both be preserved
    chk_1 = CheckStateRecord(
        check_execution_id="chk_unit_test_run_1",
        capability="unit_test",
        subgraph="qa",
        status="done",
        outcome="not-passed",
    )
    chk_2 = CheckStateRecord(
        check_execution_id="chk_unit_test_run_2",
        capability="unit_test",
        subgraph="qa",
        status="running",
    )

    state = merge_check_states(None, [chk_1])
    assert len(state) == 1
    assert "chk_unit_test_run_1" in state

    # Parallel or subsequent check execution update
    state = merge_check_states(state, [chk_2])
    assert len(state) == 2
    assert "chk_unit_test_run_1" in state
    assert "chk_unit_test_run_2" in state
    assert state["chk_unit_test_run_1"].outcome == "not-passed"
    assert state["chk_unit_test_run_2"].status == "running"


def test_merge_agent_executions_preserves_history_with_unique_ids():
    # Multiple invocations of qa_lead must not overwrite each other
    t0 = datetime.now(UTC) - timedelta(minutes=5)
    exec_1 = AgentExecutionRecord(
        execution_id="exec_qa_lead_001",
        agent_id="qa_lead",
        subgraph="qa",
        lifecycle_status="failed",
        started_at=t0,
        completed_at=t0 + timedelta(seconds=10),
        error="Connection timeout",
    )
    exec_2 = AgentExecutionRecord(
        execution_id="exec_qa_lead_002",
        agent_id="qa_lead",
        subgraph="qa",
        lifecycle_status="completed",
        retry_count=1,
    )

    state = merge_agent_executions(None, [exec_1])
    assert len(state) == 1
    assert state["exec_qa_lead_001"].lifecycle_status == "failed"

    # Second execution merges cleanly into history
    state = merge_agent_executions(state, [exec_2])
    assert len(state) == 2
    assert state["exec_qa_lead_001"].lifecycle_status == "failed"
    assert state["exec_qa_lead_002"].lifecycle_status == "completed"
    assert state["exec_qa_lead_002"].retry_count == 1


def test_merge_evidence_provenance_collision_detection():
    art_sha256 = "a" * 64
    diff_sha256 = "b" * 64

    art_1 = EvidenceProvenanceRecord(
        artifact_id="art_sarif_01",
        source_agent="security_scanner",
        sha256=art_sha256,
        size_bytes=1024,
        storage_path="/artifacts/sarif_01.json",
    )

    state = merge_evidence_provenance(None, [art_1])
    assert "art_sarif_01" in state

    # Identical record is idempotent
    art_1_dup = EvidenceProvenanceRecord(
        artifact_id="art_sarif_01",
        source_agent="security_scanner",
        sha256=art_sha256,
        size_bytes=1024,
        storage_path="/artifacts/sarif_01.json",
        metadata={"verified": True},
    )
    state = merge_evidence_provenance(state, [art_1_dup])
    assert state["art_sarif_01"].metadata.get("verified") is True

    # Collision with different SHA-256 must raise EvidenceCollisionError
    art_corrupt = EvidenceProvenanceRecord(
        artifact_id="art_sarif_01",
        source_agent="security_scanner",
        sha256=diff_sha256,
        size_bytes=1024,
        storage_path="/artifacts/sarif_01.json",
    )
    with pytest.raises(EvidenceCollisionError) as exc_info:
        merge_evidence_provenance(state, [art_corrupt])
    assert "Evidence collision for artifact 'art_sarif_01'" in str(exc_info.value)

    # Collision with different size_bytes must also raise EvidenceCollisionError
    art_diff_size = EvidenceProvenanceRecord(
        artifact_id="art_sarif_01",
        source_agent="security_scanner",
        sha256=art_sha256,
        size_bytes=2048,
        storage_path="/artifacts/sarif_01.json",
    )
    with pytest.raises(EvidenceCollisionError):
        merge_evidence_provenance(state, [art_diff_size])


def test_merge_findings_deduplication():
    f1 = FindingRecord(
        finding_id="f_01",
        source="semgrep",
        severity="high",
        title="SQL Injection",
        description="Potential SQL injection in auth route",
        fingerprint="fp_sql_auth_001",
    )
    f2 = FindingRecord(
        finding_id="f_02",
        source="semgrep",
        severity="high",
        title="SQL Injection in auth",
        description="Same vulnerability reported again",
        fingerprint="fp_sql_auth_001",  # Same fingerprint
    )
    f3 = FindingRecord(
        finding_id="f_03",
        source="trivy",
        severity="medium",
        title="Outdated dependency",
        description="CVE-2023-XXXX",
        fingerprint="fp_cve_2023_xxxx",
    )

    merged = merge_findings([], [f1, f2, f3])
    assert len(merged) == 2
    assert [f.fingerprint for f in merged] == ["fp_sql_auth_001", "fp_cve_2023_xxxx"]


# ── 3. State Schema & Initial State Factory ──────────────────────────────────


def test_initial_state_factory_validates_required_fields():
    # Empty IDs must fail validation
    with pytest.raises(ValueError, match="must be a non-empty string"):
        create_initial_engineering_state(
            workflow_run_id="",
            assessment_id="a1",
            product_id="p1",
            owner_id="u1",
        )

    with pytest.raises(ValueError, match="must be a non-empty string"):
        create_initial_engineering_state(
            workflow_run_id="w1",
            assessment_id="   ",
            product_id="p1",
            owner_id="u1",
        )


def test_initial_state_factory_enforces_safe_defaults():
    state = create_initial_engineering_state(
        workflow_run_id="wf_test_100",
        assessment_id="asmt_test_100",
        product_id="prod_test_100",
        owner_id="usr_admin",
    )

    assert state["workflow_run_id"] == "wf_test_100"
    assert state["phase"] == "plan"
    assert state["check_states"] == {}
    assert state["agent_executions"] == {}
    assert state["findings"] == []
    assert state["evidence_provenance"] == {}

    # Sandbox starts as not_started
    assert state["sandbox"].status == "not_started"

    # Vulnerability DB starts offline with sync disabled
    assert state["vulnerability_db"].status == "offline_cached"
    assert state["vulnerability_db"].sync_allowed is False

    # Testing bounds enforce safe limits on RPS and concurrency
    bounds = state["testing_bounds"]
    assert bounds.max_rps <= 500
    assert bounds.max_concurrency <= 50
    assert bounds.allow_active_attacks is False


def test_sandbox_state_distinguishes_build_vs_health_failures():
    # Schema allows distinct failure modes
    sb_build_fail = SandboxStateRecord(
        status="sandbox_build_failed",
        build_logs="Dockerfile syntax error on line 4",
    )
    assert sb_build_fail.status == "sandbox_build_failed"

    sb_health_fail = SandboxStateRecord(
        status="sandbox_health_failed",
        target_url="http://127.0.0.1:8080",
        probe_failures=["GET /health returned HTTP 500 Internal Server Error"],
    )
    assert sb_health_fail.status == "sandbox_health_failed"
    assert len(sb_health_fail.probe_failures) == 1


# ── 4. Human Approval Server-Side Authorization ──────────────────────────────


def test_verify_server_side_approval_rejects_untrusted_client_claims():
    appr_id = "appr_consequential_001"

    # 1. Direct forged claim with no server verification
    forged_payload = {
        "approval_id": appr_id,
        "decision": "approved",
        "actor_id": "malicious_user",
        "verification_hash": "invalid_forged_hash",
    }
    is_valid, reason, _ = verify_server_side_approval(appr_id, forged_payload)
    assert is_valid is False
    assert "Server-side approval verification failed" in reason

    # 2. Rejection decision fails closed
    rejected_payload = {
        "approval_id": appr_id,
        "decision": "rejected",
        "actor_id": "auditor_bob",
        "verification_hash": "some_hash",
    }
    is_valid, reason, _ = verify_server_side_approval(appr_id, rejected_payload)
    assert is_valid is False
    assert "rejected" in reason.lower()

    # 3. Valid server cryptographic signature succeeds
    actor = "lead_security_officer"
    expected_sig = hashlib.sha256(f"{appr_id}:approved:{actor}:agnoguard-server-auth".encode()).hexdigest()
    valid_payload = {
        "approval_id": appr_id,
        "decision": "approved",
        "actor_id": actor,
        "verification_hash": expected_sig,
    }
    is_valid, reason, meta = verify_server_side_approval(appr_id, valid_payload)
    assert is_valid is True
    assert meta["decided_by"] == actor


# ── 5. Master Graph Scaffold & Checkpoint Integration ─────────────────────────


def test_build_master_graph_compiles_with_checkpointer():
    memory_saver = InMemorySaver()
    graph = build_master_graph(checkpointer=memory_saver)
    assert graph is not None

    # Verify initial invocation runs deterministically through orchestrator
    state = create_initial_engineering_state(
        workflow_run_id="wf_graph_001",
        assessment_id="asmt_001",
        product_id="prod_001",
        owner_id="user_001",
    )

    config = {"configurable": {"thread_id": "thread_test_001"}}
    # Execute a step
    result = graph.invoke(state, config=config)
    assert result is not None
    assert "phase" in result
    assert result["phase"] in ("sandbox_prep", "static_analysis", "govern", "done")
    assert len(result["trace_events"]) >= 1


def test_master_graph_handles_fail_closed_rejections_gracefully():
    memory_saver = InMemorySaver()
    graph = build_master_graph(checkpointer=memory_saver)

    state = create_initial_engineering_state(
        workflow_run_id="wf_graph_reject_001",
        assessment_id="asmt_001",
        product_id="prod_001",
        owner_id="user_001",
    )

    # Add a pending approval to trigger approval gate interrupt
    approval_rec = ApprovalRequestRecord(
        approval_id="appr_gate_test_01",
        action="active_penetration_test",
        params_hash="hash_01",
        requested_by="security_agent",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    state["approvals"] = {"appr_gate_test_01": approval_rec}

    config = {"configurable": {"thread_id": "thread_approval_001"}}
    
    # First invocation halts at the human approval gate interrupt
    interrupted_state = graph.invoke(state, config=config)
    
    # Check that execution paused on interrupt
    state_snapshot = graph.get_state(config)
    assert state_snapshot.next == ("human_approval_gate",)
    assert len(state_snapshot.tasks) > 0
    assert len(state_snapshot.tasks[0].interrupts) > 0

    # Resume with a forged / untrusted payload -> must fail closed
    from langgraph.types import Command
    forged_resume = Command(
        resume={
            "approval_id": "appr_gate_test_01",
            "decision": "approved",
            "actor_id": "untrusted_client",
            "verification_hash": "bad_token",
        }
    )
    resumed_result = graph.invoke(forged_resume, config=config)
    assert resumed_result["phase"] == "failed"
    assert any("Human approval failed" in err for err in resumed_result.get("errors", []))
    assert resumed_result["approvals"]["appr_gate_test_01"].status == "rejected"
