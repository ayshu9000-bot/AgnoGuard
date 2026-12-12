"""The "no fake passes" rules, one by one. Written to fail if any single condition in the
policy engine is flipped (see the mutation test results)."""

from typing import get_args

import pytest

from app.governance.policy_engine import ReleasePolicyProfile, evaluate_release_policy
from app.governance.release import finding_fingerprint
from app.orchestration.schemas.state_schemas import CheckStateRecord, FindingRecord, SandboxStateRecord

from .test_release_policy import _state

STATUSES = get_args(CheckStateRecord.model_fields["status"].annotation)
OUTCOMES = (*get_args(get_args(CheckStateRecord.model_fields["outcome"].annotation)[0]), None)
FINISHED = ("done", "completed")


def _expected(status: str, outcome: str) -> str:
    if outcome == "not-passed" or status in ("failed", "error"):
        return "fail"
    return "pass" if outcome == "passed" and status in FINISHED else "inconclusive"


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("outcome", OUTCOMES)
def test_only_a_finished_and_passed_check_passes(status, outcome):
    result = evaluate_release_policy(_state(status=status, outcome=outcome))
    assert result.verdict == _expected(status, outcome), result.reasons


def _security_only(**sandbox):
    """A passing assessment with one source check, which needs no running target."""
    state = _state()
    check = state["check_states"]["chk_ui"].model_copy(update={"capability": "security", "subgraph": "security"})
    state["check_states"] = {"chk_ui": check}
    state["metadata"]["mandatory_checks"] = ["security"]
    state["selected_domains"] = ["security"]
    state["sandbox"] = SandboxStateRecord(status=sandbox.get("status", "not_started"))
    return state


@pytest.mark.parametrize(("domain", "profile", "verdict"), [
    ("security", "standard", "pass"),
    ("qa", "standard", "inconclusive"),
    ("devops", "standard", "inconclusive"),
    ("qa", "permissive", "pass"),
])
def test_when_a_ready_sandbox_is_needed(domain, profile, verdict):
    state = _security_only()
    state["check_states"]["chk_ui"] = state["check_states"]["chk_ui"].model_copy(update={"subgraph": domain})
    state["selected_domains"] = [domain]
    result = evaluate_release_policy(state, profile)
    assert result.verdict == verdict, result.reasons
    if verdict != "pass":
        assert any("Sandbox is 'not_started'" in r for r in result.reasons)


def test_a_runtime_check_needs_a_sandbox_under_every_profile():
    state = _state()
    state["sandbox"] = SandboxStateRecord(status="not_started")
    assert evaluate_release_policy(state, "permissive").verdict == "inconclusive"


def test_profiles_are_applied_and_an_unknown_name_means_standard():
    assert evaluate_release_policy(_state(), "strict").profile_name == "strict"
    assert evaluate_release_policy(_state(), "nonsense").profile_name == "standard"


def test_without_a_configured_list_every_recorded_check_is_mandatory():
    state = _state(status="failed", outcome="not-passed")
    del state["metadata"]["mandatory_checks"]
    result = evaluate_release_policy(state)
    assert result.verdict == "fail" and any("Mandatory checks failed: ui" in r for r in result.reasons)
    passing = _state()
    del passing["metadata"]["mandatory_checks"]
    assert evaluate_release_policy(passing).verdict == "pass"


def test_a_configured_list_of_blank_names_is_not_a_list():
    state = _state()
    state["metadata"]["mandatory_checks"] = ["  "]
    result = evaluate_release_policy(state)
    assert result.verdict == "fail" and any("No mandatory checks" in r for r in result.reasons)


@pytest.mark.parametrize(("audited", "verified"), [(2, 1), (2, 2), (1, 2)])
def test_evidence_counts_that_disagree_fail(audited, verified):
    state = _state()
    state["metadata"]["audit_report"].update(audited_artifacts_count=audited, verified_hashes_count=verified)
    result = evaluate_release_policy(state)
    assert result.verdict == "fail" and any("counts do not match" in r for r in result.reasons)


def _linked(result) -> bool:
    return not any("no linked evidence" in r for r in result.reasons)


def test_evidence_must_belong_to_the_mandatory_check():
    state = _state()
    artifact = state["evidence_provenance"]["art_test"]
    other = state["check_states"]["chk_ui"].model_copy(update={"check_execution_id": "chk_other", "capability": "security", "subgraph": "security"})
    state["check_states"]["chk_other"] = other
    state["evidence_provenance"]["art_test"] = artifact.model_copy(update={"source_check_id": "chk_other"})
    result = evaluate_release_policy(state)
    assert result.verdict == "inconclusive" and not _linked(result)


@pytest.mark.parametrize("metadata", [{"capability": "ui"}, {"capabilities": ["ui"]}])
def test_evidence_can_name_its_capability_instead_of_a_check(metadata):
    state = _state()
    state["evidence_provenance"] = {"art_test": {"metadata": metadata}}
    assert _linked(evaluate_release_policy(state))


def _medium() -> FindingRecord:
    return FindingRecord(finding_id="fnd_m", source="t", severity="medium", title="m", description="m", fingerprint="f")


def test_the_score_threshold_includes_the_threshold_itself():
    demanding = ReleasePolicyProfile(name="custom", min_composite_score=100.0)
    assert evaluate_release_policy(_security_only(), demanding).verdict == "pass"
    state = _security_only()
    state["findings"] = [_medium()]
    result = evaluate_release_policy(state, demanding)
    assert result.verdict == "fail" and any("confidence score" in r for r in result.reasons)


def test_an_accepted_finding_does_not_lower_the_score_of_its_check():
    state = _state(outcome="not-passed")
    state["findings"] = [_medium().model_copy(update={"finding_id": "fnd_x", "severity": "high"})]
    state["metadata"].update(excepted_findings=["fnd_x"], excepted_checks=["ui"])
    result = evaluate_release_policy(state)
    assert result.verdict == "pass", result.reasons


def test_an_exception_for_one_rule_does_not_cover_another_with_the_same_title():
    assert finding_fingerprint("p", "security", "RULE-1", "Title", "a.py") != finding_fingerprint("p", "security", "RULE-2", "Title", "a.py")
