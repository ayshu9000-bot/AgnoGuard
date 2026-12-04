"""Unit tests for Phase 2.1: QA Subgraph."""

import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.orchestration.schemas.agent_contracts import QALeadAnalysisOutput
from app.orchestration.schemas.state_schemas import (
    CheckStateRecord,
    SandboxStateRecord,
    TestingBoundsRecord,
)
from app.orchestration.state import (
    EngineeringState,
    create_initial_engineering_state,
)
from app.orchestration.subgraphs.qa_subgraph import (
    build_qa_subgraph,
    qa_discovery_node,
    qa_execute_node,
    qa_plan_node,
)
from app.testing.adapters.base import AdapterOutcome, ResultData
from app.testing.adapters.pytest_adapter import PytestAdapter

VALID_PID = "prd_0123456789ab"


def test_qa_discovery_and_planning():
    state = create_initial_engineering_state(
        workflow_run_id="wf_qa_disc_01",
        assessment_id="asmt_qa_01",
        product_id=VALID_PID,
        owner_id="user_qa_01",
    )

    # 1. Discovery node
    disc_update = qa_discovery_node(state)
    assert "metadata" in disc_update
    assert "qa_discovered_capabilities" in disc_update["metadata"]
    assert "unit_test" in disc_update["metadata"]["qa_discovered_capabilities"]

    # 2. Plan node
    state["metadata"] = disc_update["metadata"]
    plan_update = qa_plan_node(state)
    assert "check_states" in plan_update
    checks = plan_update["check_states"]
    assert len(checks) >= 1
    for cid, chk in checks.items():
        assert cid.startswith("chk_qa_")
        assert chk.status == "planned"
        assert chk.outcome == "not-run"
        assert chk.subgraph == "qa"


def test_qa_blocks_runtime_tests_when_sandbox_not_ready():
    state = create_initial_engineering_state(
        workflow_run_id="wf_qa_block_01",
        assessment_id="asmt_qa_01",
        product_id=VALID_PID,
        owner_id="user_qa_01",
    )
    # Sandbox is unstarted / building
    state["sandbox"] = SandboxStateRecord(status="building")
    
    # Add runtime check: api and performance
    cid_api = "chk_qa_api_123"
    cid_perf = "chk_qa_perf_123"
    state["check_states"] = {
        cid_api: CheckStateRecord(
            check_execution_id=cid_api,
            capability="api",
            subgraph="qa",
            status="planned",
        ),
        cid_perf: CheckStateRecord(
            check_execution_id=cid_perf,
            capability="performance",
            subgraph="qa",
            status="planned",
        ),
    }

    result = qa_execute_node(state)
    checks = result["check_states"]
    
    # Differentiates infrastructure failure from test failure
    assert checks[cid_api].status == "blocked"
    assert checks[cid_api].outcome == "not-run"
    assert "Infrastructure blocker: sandbox not ready" in checks[cid_api].detail

    assert checks[cid_perf].status == "blocked"
    assert checks[cid_perf].outcome == "not-run"
    assert "Infrastructure blocker: sandbox not ready" in checks[cid_perf].detail


def test_qa_execution_and_evidence_collection():
    state = create_initial_engineering_state(
        workflow_run_id="wf_qa_exec_01",
        assessment_id="asmt_qa_01",
        product_id=VALID_PID,
        owner_id="user_qa_01",
    )
    state["sandbox"] = SandboxStateRecord(
        status="ready",
        target_url="http://127.0.0.1:8000",
    )
    
    cid = "chk_qa_unit_test_999"
    state["check_states"] = {
        cid: CheckStateRecord(
            check_execution_id=cid,
            capability="unit_test",
            subgraph="qa",
            status="planned",
        )
    }

    dummy_sha256 = "c" * 64
    mock_outcome = AdapterOutcome(
        status="completed",
        tool="pytest",
        tool_version="8.0.0",
        results=[
            ResultData(name="test_login_success", status="passed", duration_ms=45),
            ResultData(
                name="test_checkout_bug",
                status="failed",
                severity="high",
                description="AssertionError: expected HTTP 200 got HTTP 500",
                duration_ms=120,
            ),
        ],
        artifacts=[
            {
                "name": "pytest_junit.xml",
                "kind": "junit",
                "label": "Pytest JUnit XML report",
                "bytes": 2048,
                "sha256": dummy_sha256,
            }
        ],
    )

    with patch.object(PytestAdapter, "run", return_value=mock_outcome):
        result = qa_execute_node(state)

    # Check updated check state
    assert cid in result["check_states"]
    chk = result["check_states"][cid]
    assert chk.status == "done"
    assert chk.outcome == "not-passed"

    # Check normalized findings
    findings = result["findings"]
    assert len(findings) == 1
    f = findings[0]
    assert f.source == "unit_test"
    assert f.severity == "high"
    assert "test_checkout_bug" in f.title

    # Check evidence provenance record
    prov = result["evidence_provenance"]
    assert len(prov) == 1
    art = list(prov.values())[0]
    assert art.source_agent == "qa_organization"
    assert art.sha256 == dummy_sha256
    assert art.size_bytes == 2048

    # Check agent execution record
    executions = result["agent_executions"]
    assert len(executions) == 1
    agent_exec = list(executions.values())[0]
    assert agent_exec.agent_id == "qa_lead"
    assert agent_exec.subgraph == "qa"
    assert agent_exec.lifecycle_status == "completed"
    assert agent_exec.metrics["findings_count"] == 1


def test_build_qa_subgraph_compilation():
    subgraph = build_qa_subgraph()
    assert subgraph is not None


@pytest.mark.parametrize("source_type", ["apk", "zip"])
def test_qa_blocked_tool_is_never_a_pass_and_adapter_gets_source_type(source_type):
    state = create_initial_engineering_state(
        workflow_run_id="wf_qa_blocked_01",
        assessment_id="asmt_qa_blocked_01",
        product_id=VALID_PID,
        owner_id="user_qa_01",
    )
    state["sandbox"] = SandboxStateRecord(status="ready", target_url="http://127.0.0.1:8000")
    state["metadata"] = {"application_profile": {"sourceType": source_type}}
    cid = "chk_qa_ui_blocked"
    state["check_states"] = {
        cid: CheckStateRecord(check_execution_id=cid, capability="ui", subgraph="qa", status="planned")
    }
    blocked = AdapterOutcome(
        status="blocked",
        tool="playwright",
        tool_version="1.0",
        detail="Target unreachable",
        results=[ResultData(name="Target reachability", status="blocked")],
    )
    module = "app.orchestration.subgraphs.qa_subgraph"
    with patch(f"{module}.source_type_of", side_effect=RuntimeError("no database")), patch(
        f"{module}.UiAdapter.run", return_value=blocked
    ) as run:
        check = qa_execute_node(state)["check_states"][cid]

    assert (check.status, check.outcome) == ("blocked", "not-run")
    assert run.call_args.args[0].discovery["sourceType"] == source_type

