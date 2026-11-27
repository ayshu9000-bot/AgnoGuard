"""Tests for Reasoning, Cross-Agent Collaboration, and Remediation (Phase 3.3 - 3.7)."""

import pytest
from pathlib import Path
from app.intelligence.reasoning import (
    analyze_qa_failure,
    correlate_security_findings,
    diagnose_devops_health,
)
from app.intelligence.remediation import generate_remediation_recommendations
from app.orchestration.collaboration import evaluate_cross_agent_collaboration, master_collaboration_node
from app.orchestration.reducers import append_collaboration_handoffs, append_remediation_recommendations
from app.orchestration.schemas.state_schemas import (
    CheckStateRecord,
    CollaborationHandoffRecord,
    FindingRecord,
    RemediationRecommendationRecord,
)
from app.orchestration.state import create_initial_engineering_state


def test_qa_failure_reasoning_heuristics_and_diagnostics():
    assertion_err = "def test_login():\n> assert response.status_code == 200\nE AssertionError: assert 500 == 200"
    analysis1 = analyze_qa_failure(assertion_err, test_name="api_test")
    assert "Assertion" in analysis1.probable_root_cause or "500" in analysis1.probable_root_cause
    assert analysis1.is_infrastructure_fault is False

    infra_err = "httpx.ConnectError: [Errno 111] Connection refused connecting to http://127.0.0.1:8000"
    analysis2 = analyze_qa_failure(infra_err, test_name="e2e_test")
    assert analysis2.is_infrastructure_fault is True


def test_security_correlation_reasoning():
    findings = [
        FindingRecord(
            finding_id="fnd_sec_01",
            source="gitleaks",
            severity="critical",
            title="Hardcoded JWT Secret",
            description="Found leaked secret in config.py",
            fingerprint="fp_secret_01",
        ),
        FindingRecord(
            finding_id="fnd_sec_02",
            source="semgrep",
            severity="high",
            title="SQL Injection in auth router",
            description="Found raw query string formatting",
            fingerprint="fp_sqli_01",
        ),
    ]

    report = correlate_security_findings(findings, run_id="run_0123456789ab")
    assert report.overall_threat_level in ("critical", "high")
    assert len(report.correlated_threats) >= 1
    assert "secret" in report.correlated_threats[0].threat_vector_summary.lower() or "credential" in report.correlated_threats[0].threat_vector_summary.lower()


def test_devops_diagnostics():
    docker_issues = ["Line 4: Run as root user", "Line 1: Use latest tag"]
    readiness = ["Failed: /health endpoint returned 503"]
    diag = diagnose_devops_health(docker_issues, readiness, run_id="run_0123456789ab")
    assert diag.operational_readiness_score < 100.0
    assert len(diag.deployment_blockers) >= 1
    assert diag.container_security_risk in ("high", "medium", "low")


def test_remediation_recommendation_generation(tmp_path: Path):
    source_file = tmp_path / "auth.py"
    source_file.write_text("JWT_SECRET = 'supersecret123'\n", encoding="utf-8")

    findings = [
        FindingRecord(
            finding_id="fnd_001",
            source="gitleaks",
            severity="critical",
            title="Hardcoded JWT Secret",
            description="Leaked token in auth.py",
            fingerprint="fp_jwt_001",
            location={"path": "auth.py", "line": 1},
        )
    ]

    recs = generate_remediation_recommendations(findings, repo_root=tmp_path, run_id="run_0123456789ab")
    assert len(recs) == 1
    rec = recs[0]
    assert rec.target_finding_id == "fnd_001"
    assert "os.environ" in rec.suggested_patch_or_fix or "secret" in rec.suggested_patch_or_fix.lower()
    assert rec.confidence_score > 0.0


def test_cross_agent_collaboration_handoff_and_loop_bound():
    state = create_initial_engineering_state(
        workflow_run_id="run_0123456789ab",
        assessment_id="asm_0123456789ab",
        product_id="prd_0123456789ab",
        owner_id="usr_0123456789ab",
    )

    # Simulate failing API check
    state["check_states"]["chk_api_01"] = CheckStateRecord(
        check_execution_id="chk_api_01",
        capability="api",
        subgraph="qa",
        status="done",
        outcome="not-passed",
        detail="HTTP 500 internal server error during schemathesis fuzzing",
    )

    handoffs = evaluate_cross_agent_collaboration(state)
    assert len(handoffs) >= 1
    h = handoffs[0]
    assert h.source_organization == "qa"
    assert h.target_organization == "security"
    assert h.handoff_counter == 1

    # Verify reducer enforces loop bound <= 5
    valid_record = h
    append_collaboration_handoffs([], [valid_record])

    invalid_record = valid_record.model_copy(update={"handoff_counter": 6})
    with pytest.raises(ValueError, match="exceeded loop limit"):
        append_collaboration_handoffs([], [invalid_record])


def test_master_collaboration_node():
    state = create_initial_engineering_state(
        workflow_run_id="run_0123456789ab",
        assessment_id="asm_0123456789ab",
        product_id="prd_0123456789ab",
        owner_id="usr_0123456789ab",
    )
    state["findings"].append(
        FindingRecord(
            finding_id="fnd_hadolint_01",
            source="hadolint",
            severity="medium",
            title="Do not use root user in Dockerfile",
            description="Use non-root user",
            fingerprint="fp_hadolint_01",
        )
    )

    out = master_collaboration_node(state)
    assert "collaboration_handoffs" in out
    assert "remediation_recommendations" in out
    assert len(out["remediation_recommendations"]) >= 1
