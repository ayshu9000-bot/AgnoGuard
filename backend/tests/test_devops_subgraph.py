"""Unit tests for Phase 2.3: DevOps Subgraph."""

from unittest.mock import patch

from app.orchestration.schemas.agent_contracts import DevOpsLeadAnalysisOutput
from app.orchestration.schemas.state_schemas import (
    CheckStateRecord,
    SandboxStateRecord,
)
from app.orchestration.state import (
    EngineeringState,
    create_initial_engineering_state,
)
from app.orchestration.subgraphs.devops_subgraph import (
    build_devops_subgraph,
    devops_execute_node,
    devops_intake_node,
    devops_plan_node,
)
from app.testing.adapters.base import AdapterOutcome, ResultData
from app.testing.adapters.deployment_adapter import DeploymentAdapter

VALID_PID = "prd_0123456789ab"


def test_devops_intake_and_planning():
    state = create_initial_engineering_state(
        workflow_run_id="wf_devops_plan_01",
        assessment_id="asmt_devops_01",
        product_id=VALID_PID,
        owner_id="user_devops_01",
    )

    intake_res = devops_intake_node(state)
    assert "metadata" in intake_res
    state["metadata"] = intake_res["metadata"]

    plan_res = devops_plan_node(state)
    checks = plan_res["check_states"]
    assert len(checks) >= 2
    for c in checks.values():
        assert c.subgraph == "devops"
        assert c.status == "planned"


def test_devops_blocks_health_probe_when_sandbox_not_ready():
    state = create_initial_engineering_state(
        workflow_run_id="wf_devops_block_01",
        assessment_id="asmt_devops_01",
        product_id=VALID_PID,
        owner_id="user_devops_01",
    )
    # Sandbox unstarted
    state["sandbox"] = SandboxStateRecord(status="not_started")
    
    cid_health = "chk_devops_health_404"
    state["check_states"] = {
        cid_health: CheckStateRecord(
            check_execution_id=cid_health,
            capability="deployment",
            subgraph="devops",
            status="planned",
            detail="Application health probe discovery and validation",
        )
    }

    res = devops_execute_node(state)
    checks = res["check_states"]
    assert checks[cid_health].status == "blocked"
    assert "sandbox not ready" in checks[cid_health].detail.lower()


def test_devops_execution_and_finding_normalization():
    state = create_initial_engineering_state(
        workflow_run_id="wf_devops_exec_01",
        assessment_id="asmt_devops_01",
        product_id=VALID_PID,
        owner_id="user_devops_01",
    )
    cid_src = "chk_devops_readiness_505"
    state["check_states"] = {
        cid_src: CheckStateRecord(
            check_execution_id=cid_src,
            capability="deployment",
            subgraph="devops",
            status="planned",
            detail="Source readiness check",
        )
    }

    dummy_sha256 = "e" * 64
    mock_outcome = AdapterOutcome(
        status="completed",
        tool="deployment",
        tool_version="bundle-1",
        results=[
            ResultData(
                name="Missing .dockerignore",
                status="failed",
                severity="medium",
                code="DEP-IGNORE",
                description="The repository contains a Dockerfile but no .dockerignore file.",
            ),
            ResultData(
                name="Hadolint: Pin package versions",
                status="failed",
                severity="high",
                code="DL3008",
                description="Pin versions in apt get install",
            ),
        ],
        artifacts=[
            {
                "name": "deployment_lint.json",
                "kind": "json",
                "label": "Hadolint Report",
                "bytes": 1024,
                "sha256": dummy_sha256,
            }
        ],
    )

    with patch.object(DeploymentAdapter, "run", return_value=mock_outcome):
        res = devops_execute_node(state)

    # Check status
    assert cid_src in res["check_states"]
    chk = res["check_states"][cid_src]
    assert chk.status == "done"
    assert chk.outcome == "not-passed"

    # Check findings
    findings = res["findings"]
    assert len(findings) == 2
    f_high = next(f for f in findings if f.severity == "high")
    assert "Hadolint: Pin package versions" in f_high.title

    # Check evidence provenance
    prov = res["evidence_provenance"]
    assert len(prov) == 1
    art = list(prov.values())[0]
    assert art.source_agent == "devops_organization"
    assert art.sha256 == dummy_sha256

    # Check agent execution
    agent_exec = list(res["agent_executions"].values())[0]
    assert agent_exec.agent_id == "devops_lead"
    assert agent_exec.subgraph == "devops"
    assert agent_exec.metrics["blockers_count"] == 1


def test_build_devops_subgraph_compilation():
    subgraph = build_devops_subgraph()
    assert subgraph is not None
