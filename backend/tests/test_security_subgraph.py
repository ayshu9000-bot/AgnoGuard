"""Unit tests for Phase 2.2: Security Subgraph."""

from unittest.mock import patch

from app.orchestration.schemas.agent_contracts import SecurityLeadAnalysisOutput
from app.orchestration.schemas.state_schemas import (
    CheckStateRecord,
    SandboxStateRecord,
    TestingBoundsRecord,
)
from app.orchestration.state import (
    EngineeringState,
    create_initial_engineering_state,
)
from app.orchestration.subgraphs.security_subgraph import (
    build_security_subgraph,
    security_execute_node,
    security_intake_node,
    security_plan_node,
)
from app.testing.adapters.base import AdapterOutcome, ResultData
from app.testing.adapters.security_adapter import SecurityAdapter

VALID_PID = "prd_0123456789ab"


def test_security_intake_and_planning():
    state = create_initial_engineering_state(
        workflow_run_id="wf_sec_plan_01",
        assessment_id="asmt_sec_01",
        product_id=VALID_PID,
        owner_id="user_sec_01",
    )

    # Intake node
    intake_res = security_intake_node(state)
    assert "metadata" in intake_res
    state["metadata"] = intake_res["metadata"]

    # Plan node
    plan_res = security_plan_node(state)
    checks = plan_res["check_states"]
    caps = {c.capability for c in checks.values()}
    
    # Must always include secrets and sast
    assert "secrets" in caps
    assert "sast" in caps
    assert "dast" in caps


def test_security_blocks_dast_when_sandbox_not_ready():
    state = create_initial_engineering_state(
        workflow_run_id="wf_sec_block_01",
        assessment_id="asmt_sec_01",
        product_id=VALID_PID,
        owner_id="user_sec_01",
    )
    # Sandbox not started
    state["sandbox"] = SandboxStateRecord(status="not_started")
    
    cid_dast = "chk_sec_dast_101"
    state["check_states"] = {
        cid_dast: CheckStateRecord(
            check_execution_id=cid_dast,
            capability="dast",
            subgraph="security",
            status="planned",
        )
    }

    res = security_execute_node(state)
    checks = res["check_states"]
    assert checks[cid_dast].status == "blocked"
    assert checks[cid_dast].outcome == "not-run"
    assert "sandbox not ready" in checks[cid_dast].detail.lower()


def test_security_blocks_dast_when_host_out_of_scope():
    state = create_initial_engineering_state(
        workflow_run_id="wf_sec_scope_01",
        assessment_id="asmt_sec_01",
        product_id=VALID_PID,
        owner_id="user_sec_01",
    )
    # Sandbox points to an external / un-whitelisted host
    state["sandbox"] = SandboxStateRecord(
        status="ready",
        target_url="http://unauthorized.evil.com:8080",
    )
    state["testing_bounds"] = TestingBoundsRecord(
        allowed_hosts=["127.0.0.1", "localhost"],
    )

    cid_dast = "chk_sec_dast_202"
    state["check_states"] = {
        cid_dast: CheckStateRecord(
            check_execution_id=cid_dast,
            capability="dast",
            subgraph="security",
            status="planned",
        )
    }

    res = security_execute_node(state)
    checks = res["check_states"]
    assert checks[cid_dast].status == "blocked"
    assert "not in allowed_hosts scope" in checks[cid_dast].detail


def test_security_execution_and_finding_normalization():
    state = create_initial_engineering_state(
        workflow_run_id="wf_sec_exec_01",
        assessment_id="asmt_sec_01",
        product_id=VALID_PID,
        owner_id="user_sec_01",
    )
    cid_sast = "chk_sec_sast_303"
    state["check_states"] = {
        cid_sast: CheckStateRecord(
            check_execution_id=cid_sast,
            capability="sast",
            subgraph="security",
            status="planned",
        )
    }

    dummy_sha256 = "d" * 64
    mock_outcome = AdapterOutcome(
        status="completed",
        tool="security",
        tool_version="bundle-1",
        results=[
            ResultData(
                name="Semgrep: Hardcoded JWT Secret",
                status="failed",
                severity="critical",
                code="CWE-798",
                description="Use of hardcoded cryptographic secret in auth.py line 42",
            )
        ],
        artifacts=[
            {
                "name": "semgrep_report.json",
                "kind": "json",
                "label": "Semgrep SAST Report",
                "bytes": 4096,
                "sha256": dummy_sha256,
            }
        ],
    )

    with patch.object(SecurityAdapter, "run", return_value=mock_outcome):
        res = security_execute_node(state)

    # Check status
    assert cid_sast in res["check_states"]
    chk = res["check_states"][cid_sast]
    assert chk.status == "done"
    assert chk.outcome == "not-passed"

    # Check findings
    findings = res["findings"]
    assert len(findings) == 1
    f = findings[0]
    assert f.source == "sast"
    assert f.severity == "critical"
    assert f.cwe_id == "CWE-798"
    assert "Hardcoded JWT Secret" in f.title

    # Check evidence provenance
    prov = res["evidence_provenance"]
    assert len(prov) == 1
    art = list(prov.values())[0]
    assert art.source_agent == "security_organization"
    assert art.sha256 == dummy_sha256
    assert art.size_bytes == 4096

    # Check agent execution
    agent_exec = list(res["agent_executions"].values())[0]
    assert agent_exec.agent_id == "security_lead"
    assert agent_exec.subgraph == "security"
    assert agent_exec.metrics["max_severity"] == "critical"


def test_build_security_subgraph_compilation():
    subgraph = build_security_subgraph()
    assert subgraph is not None
