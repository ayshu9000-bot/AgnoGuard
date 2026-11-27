"""Comprehensive Unit & Integration Tests for Phase 4:
Deterministic Governance, Multi-Dimensional Risk Scoring, and Cryptographically Signed Release Passport.
"""

from datetime import UTC, datetime
import pytest
from app.governance.history import ReleaseDiff, compute_release_diff
from app.governance.passport import (
    ReleasePassport,
    generate_release_passport,
    sign_passport_payload,
    verify_release_passport,
)
from app.governance.policy_engine import (
    PRESET_PROFILES,
    PolicyEvaluationResult,
    ReleasePolicyProfile,
    evaluate_release_policy,
)
from app.governance.scoring import (
    RiskScoreBreakdown,
    compute_devops_score,
    compute_qa_score,
    compute_release_risk_score,
    compute_security_score,
)
from app.orchestration.graph import master_governance_node
from app.orchestration.schemas.state_schemas import (
    CheckStateRecord,
    EvidenceProvenanceRecord,
    FindingRecord,
    SandboxStateRecord,
)
from app.orchestration.state import create_initial_engineering_state


def test_deterministic_scoring_components():
    # 1. QA Scoring
    checks = {
        "chk_1": CheckStateRecord(
            check_execution_id="chk_1",
            capability="unit_test",
            subgraph="qa",
            status="done",
            outcome="passed",
        ),
        "chk_2": CheckStateRecord(
            check_execution_id="chk_2",
            capability="api",
            subgraph="qa",
            status="done",
            outcome="not-passed",
        ),
    }
    qa_score, penalties = compute_qa_score(checks)
    assert qa_score == 50.0
    assert len(penalties) == 1

    # 2. Security Scoring
    findings = [
        FindingRecord(
            finding_id="fnd_1",
            source="semgrep",
            severity="critical",
            title="SQL Injection",
            description="desc",
            fingerprint="fp1",
        ),
        FindingRecord(
            finding_id="fnd_2",
            source="trivy",
            severity="medium",
            title="Outdated lib",
            description="desc",
            fingerprint="fp2",
        ),
    ]
    sec_score, sec_penalties = compute_security_score(findings)
    # 100 - 35 (crit) - 7 (med) = 58.0
    assert sec_score == 58.0
    assert len(sec_penalties) == 2

    # 3. DevOps Scoring
    state = create_initial_engineering_state(
        workflow_run_id="run_0123456789ab",
        assessment_id="asm_0123456789ab",
        product_id="prd_0123456789ab",
        owner_id="usr_0123456789ab",
    )
    state["sandbox"] = SandboxStateRecord(status="sandbox_health_failed")
    dev_score, dev_penalties = compute_devops_score(state)
    assert dev_score == 80.0
    assert "health probes failed" in dev_penalties[0]


def test_composite_risk_score_and_grade():
    state = create_initial_engineering_state(
        workflow_run_id="run_0123456789ab",
        assessment_id="asm_0123456789ab",
        product_id="prd_0123456789ab",
        owner_id="usr_0123456789ab",
    )
    # Clean run with all passing checks
    state["check_states"]["chk_qa"] = CheckStateRecord(
        check_execution_id="chk_qa",
        capability="unit_test",
        subgraph="qa",
        status="done",
        outcome="passed",
    )
    state["check_states"]["chk_dev"] = CheckStateRecord(
        check_execution_id="chk_dev",
        capability="deployment",
        subgraph="devops",
        status="done",
        outcome="passed",
    )

    breakdown = compute_release_risk_score(state)
    assert breakdown.composite_score == 100.0
    assert breakdown.grade == "A"
    assert breakdown.risk_level == "minimal"


def test_policy_engine_profiles():
    state = create_initial_engineering_state(
        workflow_run_id="run_0123456789ab",
        assessment_id="asm_0123456789ab",
        product_id="prd_0123456789ab",
        owner_id="usr_0123456789ab",
    )
    # Add 1 high finding
    state["findings"].append(
        FindingRecord(
            finding_id="fnd_h1",
            source="semgrep",
            severity="high",
            title="Insecure cookie",
            description="desc",
            fingerprint="fp_h1",
        )
    )

    # Under strict profile: max_high_findings = 0 -> MUST FAIL
    res_strict = evaluate_release_policy(state, profile_override="strict")
    assert res_strict.verdict == "fail"
    assert any("High findings" in r for r in res_strict.reasons)

    # Under standard profile: max_high_findings = 1 -> CAN PASS if score >= 75
    res_std = evaluate_release_policy(state, profile_override="standard")
    assert res_std.verdict == "pass"


def test_cryptographically_signed_release_passport_and_tamper_evidence():
    state = create_initial_engineering_state(
        workflow_run_id="run_0123456789ab",
        assessment_id="asm_0123456789ab",
        product_id="prd_0123456789ab",
        owner_id="usr_0123456789ab",
    )
    # Add evidence artifact
    sha = "a" * 64
    state["evidence_provenance"]["art_1"] = EvidenceProvenanceRecord(
        artifact_id="art_1",
        source_agent="qa",
        sha256=sha,
        size_bytes=1024,
        storage_path="/data/evidence/art_1.json",
    )

    eval_result = evaluate_release_policy(state, profile_override="standard")
    passport = generate_release_passport(state, eval_result, product_name="Test Product")

    assert isinstance(passport, ReleasePassport)
    assert passport.signature != ""
    assert passport.evidence_chain_root != ""
    assert len(passport.evidence_manifest) == 1

    # 1. Untampered verification passes
    is_valid, msg = verify_release_passport(passport)
    assert is_valid is True
    assert "verified successfully" in msg

    # 2. Tampered verdict fails verification
    tampered_data = passport.model_dump()
    tampered_data["verdict"] = "fail" if passport.verdict == "pass" else "pass"
    is_valid_tampered, tampered_msg = verify_release_passport(tampered_data)
    assert is_valid_tampered is False
    assert "tamper" in tampered_msg.lower() or "forged" in tampered_msg.lower() or "failed" in tampered_msg.lower()

    # 3. Tampered evidence hash fails signature verification
    tampered_evidence = passport.model_dump()
    tampered_evidence["evidence_manifest"][0]["sha256"] = "b" * 64
    is_valid_ev, ev_msg = verify_release_passport(tampered_evidence)
    assert is_valid_ev is False
    assert "digital signature verification failed" in ev_msg.lower() or "altered or forged" in ev_msg.lower()

    # 4. Re-signed with mismatched evidence chain root fails root verification
    from app.governance.passport import sign_passport_payload
    tampered_evidence["signature"] = sign_passport_payload(tampered_evidence)
    is_valid_root, root_msg = verify_release_passport(tampered_evidence)
    assert is_valid_root is False
    assert "evidence chain root mismatch" in root_msg.lower()


def test_release_diff_and_regression_detection():
    state1 = create_initial_engineering_state(
        workflow_run_id="run_012345678901",
        assessment_id="asm_012345678901",
        product_id="prd_0123456789ab",
        owner_id="usr_0123456789ab",
    )
    eval1 = evaluate_release_policy(state1)
    pass1 = generate_release_passport(state1, eval1, product_name="Baseline Product")

    state2 = create_initial_engineering_state(
        workflow_run_id="run_012345678902",
        assessment_id="asm_012345678902",
        product_id="prd_0123456789ab",
        owner_id="usr_0123456789ab",
    )
    # Introduce critical security finding in release 2
    state2["findings"].append(
        FindingRecord(
            finding_id="fnd_reg_01",
            source="semgrep",
            severity="critical",
            title="Remote Code Execution",
            description="desc",
            fingerprint="fp_rce_reg",
        )
    )
    eval2 = evaluate_release_policy(state2)
    pass2 = generate_release_passport(state2, eval2, product_name="Target Product")

    diff = compute_release_diff(baseline=pass1, target=pass2)
    assert diff.regressed is True
    assert diff.new_findings_count == 1
    assert diff.score_delta < 0
    assert "Regression detected" in diff.summary


def test_master_governance_node_generates_signed_passport():
    state = create_initial_engineering_state(
        workflow_run_id="run_0123456789ab",
        assessment_id="asm_0123456789ab",
        product_id="prd_0123456789ab",
        owner_id="usr_0123456789ab",
    )

    out = master_governance_node(state)
    assert "governance_verdict" in out
    assert "metadata" in out
    meta = out["metadata"]
    assert "risk_score" in meta
    assert "release_passport" in meta

    passport_data = meta["release_passport"]
    assert passport_data["signature"] != ""
    assert passport_data["verdict"] == out["governance_verdict"]

    # Verify the generated passport directly from node metadata
    is_valid, _ = verify_release_passport(passport_data)
    assert is_valid is True
