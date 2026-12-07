from app.governance.policy_engine import ReleasePolicyProfile, evaluate_release_policy
from app.governance.scoring import compute_qa_score
from app.orchestration.schemas.state_schemas import CheckStateRecord, EvidenceProvenanceRecord, SandboxStateRecord
from app.orchestration.state import create_initial_engineering_state


def _state(*, status: str = "done", outcome: str = "passed"):
    state = create_initial_engineering_state(
        workflow_run_id="wf_test",
        assessment_id="asm_test",
        product_id="prd_test",
        owner_id="usr_test",
        mode="langgraph",
    )
    check = CheckStateRecord(
        check_execution_id="chk_ui",
        capability="ui",
        subgraph="qa",
        status=status,
        outcome=outcome,
        run_id="run_test" if outcome != "not-run" else None,
    )
    state["check_states"] = {check.check_execution_id: check}
    state["metadata"] = {
        "mandatory_checks": ["ui"],
        "release_binding": {
            "organization_id": "org_test",
            "project_id": "proj_test",
            "source_snapshot_digest": "b" * 64,
            "artifact_digest": "c" * 64,
        },
        "audit_report": {
            "audit_passed": True,
            "audited_artifacts_count": 1,
            "verified_hashes_count": 1,
        },
    }
    state["evidence_provenance"] = {
        "art_test": EvidenceProvenanceRecord(
            artifact_id="art_test",
            source_agent="qa",
            source_check_id=check.check_execution_id,
            sha256="a" * 64,
            size_bytes=1,
            storage_path="evidence/test.json",
        )
    }
    state["sandbox"] = SandboxStateRecord(status="ready")
    return state


def test_all_required_checks_with_audited_evidence_and_ready_sandbox_pass():
    result = evaluate_release_policy(_state())

    assert result.verdict == "pass"
    assert result.policy_version
    assert result.policy_compliance["evidence_hashes_verified"] is True
    assert result.policy_compliance["sandbox_healthy"] is True



def test_empty_assessment_fails_closed():
    state = _state()
    state["check_states"] = {}
    state["metadata"]["mandatory_checks"] = []
    state["evidence_provenance"] = {}
    state["metadata"]["audit_report"] = {"audit_passed": True, "audited_artifacts_count": 0, "verified_hashes_count": 0}

    result = evaluate_release_policy(state)

    assert result.verdict == "fail"
    assert any("No mandatory checks" in reason for reason in result.reasons)


def test_missing_audit_is_inconclusive():
    state = _state()
    state["metadata"].pop("audit_report")

    result = evaluate_release_policy(state)

    assert result.verdict == "inconclusive"
    assert any("Evidence audit is missing" in reason for reason in result.reasons)


def test_missing_immutable_release_identity_is_inconclusive():
    state = _state()
    state["metadata"].pop("release_binding")

    result = evaluate_release_policy(state)

    assert result.verdict == "inconclusive"
    assert any("Release source/artifact identity is incomplete" in reason for reason in result.reasons)


def test_missing_artifact_is_inconclusive():
    state = _state()
    state["evidence_provenance"] = {}
    state["metadata"]["audit_report"] = {"audit_passed": True, "audited_artifacts_count": 0, "verified_hashes_count": 0}

    result = evaluate_release_policy(state)

    assert result.verdict == "inconclusive"
    assert any("No retrievable evidence" in reason for reason in result.reasons)


def test_audit_count_mismatch_fails_closed():
    state = _state()
    state["metadata"]["audit_report"]["verified_hashes_count"] = 0

    result = evaluate_release_policy(state)

    assert result.verdict == "fail"
    assert any("Evidence audit counts" in reason for reason in result.reasons)


def test_skipped_mandatory_check_is_inconclusive():
    result = evaluate_release_policy(_state(status="skipped", outcome="not-run"))

    assert result.verdict == "inconclusive"
    assert any("skipped" in reason for reason in result.reasons)


def test_missing_mandatory_check_is_inconclusive():
    state = _state()
    state["check_states"] = {}

    result = evaluate_release_policy(state)

    assert result.verdict == "inconclusive"
    assert any("not executed: ui" in reason for reason in result.reasons)


def test_failed_mandatory_check_is_blocked():
    result = evaluate_release_policy(_state(status="failed", outcome="not-passed"))

    assert result.verdict == "fail"
    assert any("Mandatory checks failed" in reason for reason in result.reasons)


def test_unhealthy_sandbox_blocks_release():
    state = _state()
    state["sandbox"] = SandboxStateRecord(status="sandbox_health_failed")

    result = evaluate_release_policy(state)

    assert result.verdict == "fail"
    assert any("healthy ready target" in reason for reason in result.reasons)


def test_no_qa_checks_do_not_receive_a_perfect_score():
    score, penalties = compute_qa_score({})

    assert score == 0
    assert penalties


def test_permissive_profile_cannot_waive_evidence_or_allow_mock_execution():
    state = _state()
    state["execution_mode"] = "mock_execution"
    state["metadata"].pop("audit_report")
    permissive = ReleasePolicyProfile(
        name="permissive",
        require_evidence_audit_pass=False,
        enforce_real_execution=False,
        require_sandbox_healthy=False,
    )

    result = evaluate_release_policy(state, permissive)

    assert result.verdict == "fail"
    assert any("Mock execution" in reason for reason in result.reasons)
    assert any("Evidence audit is missing" in reason for reason in result.reasons)

