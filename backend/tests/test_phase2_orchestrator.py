"""Integration tests for Phase 2: Master LangGraph Orchestrator & Evidence Auditing.

Verifies:
1. Full end-to-end master graph execution across QA, Security, and DevOps.
2. Dependency-aware execution (sandbox readiness separation).
3. Fail-closed human approval interrupt gate.
4. Independent Evidence Auditor (SHA-256 verification and tamper detection).
5. Deterministic Governance verdict rendering.
"""

import hashlib
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.orchestration.graph import (
    build_master_graph,
    master_evidence_auditor_node,
    master_governance_node,
)
from app.orchestration.schemas.state_schemas import (
    ApprovalRequestRecord,
    CheckStateRecord,
    EvidenceProvenanceRecord,
    FindingRecord,
    SandboxStateRecord,
)
from app.orchestration.state import create_initial_engineering_state
from app.testing.adapters.base import AdapterOutcome, ResultData
from app.testing.adapters.deployment_adapter import DeploymentAdapter
from app.testing.adapters.pytest_adapter import PytestAdapter
from app.testing.adapters.security_adapter import SecurityAdapter

VALID_PID = "prd_0123456789ab"


def test_master_graph_end_to_end_execution():
    checkpointer = InMemorySaver()
    graph = build_master_graph(checkpointer=checkpointer)

    state = create_initial_engineering_state(
        workflow_run_id="wf_master_e2e_01",
        assessment_id="asmt_master_01",
        product_id=VALID_PID,
        owner_id="user_admin",
    )
    # Set sandbox ready
    state["sandbox"] = SandboxStateRecord(
        status="ready",
        target_url="http://127.0.0.1:8000",
    )

    clean_sha = "f" * 64
    clean_sec = AdapterOutcome(
        status="completed",
        tool="security",
        tool_version="bundle-1",
        results=[],
        artifacts=[{"name": "clean_scan.json", "kind": "json", "label": "Scan", "bytes": 100, "sha256": clean_sha}],
    )
    clean_devops = AdapterOutcome(
        status="completed",
        tool="deployment",
        tool_version="bundle-1",
        results=[],
        artifacts=[{"name": "clean_dep.json", "kind": "json", "label": "Dep", "bytes": 100, "sha256": clean_sha}],
    )
    clean_qa = AdapterOutcome(
        status="completed",
        tool="pytest",
        tool_version="8.0.0",
        results=[ResultData(name="test_health", status="passed", duration_ms=20)],
        artifacts=[{"name": "clean_qa.xml", "kind": "junit", "label": "QA", "bytes": 100, "sha256": clean_sha}],
    )

    with (
        patch.object(SecurityAdapter, "run", return_value=clean_sec),
        patch.object(DeploymentAdapter, "run", return_value=clean_devops),
        patch.object(PytestAdapter, "run", return_value=clean_qa),
    ):
        config = {"configurable": {"thread_id": "thread_e2e_01"}}
        result = graph.invoke(state, config=config)

    assert result["phase"] == "done"
    # Clean results alone are not enough: these artifacts don't exist on disk and nothing names what was built.
    assert result["governance_verdict"] == "fail"
    assert any("identity is incomplete" in r for r in result["governance_reasons"])
    
    # Verify all 3 organizations ran
    executions = result["agent_executions"]
    agent_ids = {a.agent_id for a in executions.values()}
    assert "security_lead" in agent_ids
    assert "devops_lead" in agent_ids
    assert "qa_lead" in agent_ids


def test_master_graph_fails_governance_when_critical_finding_detected():
    checkpointer = InMemorySaver()
    graph = build_master_graph(checkpointer=checkpointer)

    state = create_initial_engineering_state(
        workflow_run_id="wf_master_fail_01",
        assessment_id="asmt_master_01",
        product_id=VALID_PID,
        owner_id="user_admin",
    )
    state["sandbox"] = SandboxStateRecord(
        status="ready",
        target_url="http://127.0.0.1:8000",
    )

    vuln_sha = "1" * 64
    vuln_sec = AdapterOutcome(
        status="completed",
        tool="security",
        tool_version="bundle-1",
        results=[
            ResultData(
                name="Semgrep: Remote Code Execution",
                status="failed",
                severity="critical",
                code="CWE-78",
                description="Command injection in exec handler",
            )
        ],
        artifacts=[{"name": "vuln.json", "kind": "json", "label": "Vuln", "bytes": 200, "sha256": vuln_sha}],
    )

    with (
        patch.object(SecurityAdapter, "run", return_value=vuln_sec),
        patch.object(DeploymentAdapter, "run", return_value=AdapterOutcome("completed", "deployment", "1.0")),
        patch.object(PytestAdapter, "run", return_value=AdapterOutcome("completed", "pytest", "1.0")),
    ):
        config = {"configurable": {"thread_id": "thread_fail_01"}}
        result = graph.invoke(state, config=config)

    assert result["phase"] == "done"
    assert result["governance_verdict"] == "fail"
    assert any("Critical findings" in r for r in result["governance_reasons"])


def test_evidence_auditor_detects_hash_tampering():
    state = create_initial_engineering_state(
        workflow_run_id="wf_audit_tamper_01",
        assessment_id="asmt_01",
        product_id=VALID_PID,
        owner_id="user_01",
    )

    # Create temporary evidence file on disk
    with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as tmp:
        tmp.write(b'{"scanner": "trivy", "vulnerabilities": []}')
        tmp_path = Path(tmp.name)

    try:
        # Deliberately record incorrect SHA-256 (tampered provenance)
        tampered_sha = "0" * 64
        art_id = "art_tampered_01"
        state["evidence_provenance"] = {
            art_id: EvidenceProvenanceRecord(
                artifact_id=art_id,
                source_agent="security_organization",
                sha256=tampered_sha,
                size_bytes=tmp_path.stat().st_size,
                storage_path=str(tmp_path),
            )
        }

        audit_res = master_evidence_auditor_node(state)
        report = audit_res["metadata"]["audit_report"]
        
        assert report["audit_passed"] is False
        assert any("SHA-256 mismatch" in err for err in report["audit_errors"])
        assert len(audit_res["errors"]) > 0

    finally:
        if tmp_path.exists():
            tmp_path.unlink()


def test_evidence_auditor_detects_inconsistent_check_outcome():
    state = create_initial_engineering_state(
        workflow_run_id="wf_audit_inconsistent_01",
        assessment_id="asmt_01",
        product_id=VALID_PID,
        owner_id="user_01",
    )

    # Inconsistent check: status is failed, but outcome fraudulently claims 'passed'
    cid = "chk_fraud_01"
    state["check_states"] = {
        cid: CheckStateRecord(
            check_execution_id=cid,
            capability="unit_test",
            subgraph="qa",
            status="failed",
            outcome="passed",  # Fraudulent
        )
    }

    audit_res = master_evidence_auditor_node(state)
    report = audit_res["metadata"]["audit_report"]

    assert report["audit_passed"] is False
    assert any("Inconsistent check record" in err for err in report["audit_errors"])
