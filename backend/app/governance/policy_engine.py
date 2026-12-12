"""Configurable Release Policy and Governance Engine for AgnoGuard.

Evaluates deterministic release criteria across strict, standard, and permissive profiles.
Independent of LLM suggestions, prompt injection, and adversarial claims.
"""

from dataclasses import dataclass
import re
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

from .scoring import RiskScoreBreakdown, compute_release_risk_score
from ..orchestration.state import EngineeringState

PolicyProfileName = Literal["strict", "standard", "permissive", "custom"]


class ReleasePolicyProfile(BaseModel):
    """Configurable release gating rules."""

    model_config = ConfigDict(extra="forbid")

    name: PolicyProfileName = "standard"
    min_composite_score: float = Field(default=75.0, ge=0.0, le=100.0)
    max_critical_findings: int = 0
    max_high_findings: int = 0
    allow_failed_checks: bool = False  # Legacy setting; failed mandatory checks always block.
    require_sandbox_healthy: bool = True
    require_evidence_audit_pass: bool = True  # Legacy setting; release always requires an audit.
    enforce_real_execution: bool = True  # Legacy setting; simulated runs never satisfy release.


PRESET_PROFILES: dict[PolicyProfileName, ReleasePolicyProfile] = {
    "strict": ReleasePolicyProfile(
        name="strict",
        min_composite_score=85.0,
        max_critical_findings=0,
        max_high_findings=0,
        allow_failed_checks=False,
        require_sandbox_healthy=True,
        require_evidence_audit_pass=True,
        enforce_real_execution=True,
    ),
    "standard": ReleasePolicyProfile(
        name="standard",
        min_composite_score=75.0,
        max_critical_findings=0,
        max_high_findings=0,  # A high finding needs a fix or an approved exception
        allow_failed_checks=False,
        require_sandbox_healthy=True,
        require_evidence_audit_pass=True,
        enforce_real_execution=True,
    ),
    "permissive": ReleasePolicyProfile(
        name="permissive",
        min_composite_score=60.0,
        max_critical_findings=0,
        max_high_findings=3,
        allow_failed_checks=True,
        require_sandbox_healthy=False,
        require_evidence_audit_pass=True,
        enforce_real_execution=False,
    ),
}


@dataclass
class PolicyEvaluationResult:
    verdict: Literal["pass", "fail", "inconclusive"]
    profile_name: str
    reasons: list[str]
    risk_score: RiskScoreBreakdown
    policy_compliance: dict[str, bool]
    policy_version: str = "release-policy-v1"


POLICY_VERSION = "release-policy-v1"


def _value(record: Any, name: str, default: Any = None) -> Any:
    """Read a field from either a validated state model or a serialized checkpoint."""
    if isinstance(record, dict):
        return record.get(name, default)
    return getattr(record, name, default)


def evaluate_release_policy(
    state: EngineeringState,
    profile_override: PolicyProfileName | ReleasePolicyProfile | None = None,
) -> PolicyEvaluationResult:
    """Evaluates release eligibility deterministically against the selected policy profile."""
    # Resolve profile
    if isinstance(profile_override, ReleasePolicyProfile):
        profile = profile_override
    elif isinstance(profile_override, str) and profile_override in PRESET_PROFILES:
        profile = PRESET_PROFILES[profile_override]
    else:
        # Check if product or state metadata requested a specific profile
        meta_profile = state.get("metadata", {}).get("policy_profile")
        profile = PRESET_PROFILES.get(meta_profile, PRESET_PROFILES["standard"])

    reasons: list[str] = []
    compliance: dict[str, bool] = {}
    failed_reasons: list[str] = []
    incomplete_reasons: list[str] = []

    # Compute deterministic scores
    risk_score = compute_release_risk_score(state)

    # Approved risk exceptions, supplied by the server. Results stay as they are; the policy looks past them.
    excepted_findings = set((state.get("metadata") or {}).get("excepted_findings") or [])
    excepted_checks = set((state.get("metadata") or {}).get("excepted_checks") or [])
    open_findings = [f for f in state.get("findings", []) if _value(f, "finding_id") not in excepted_findings]
    gate_score = risk_score
    if excepted_findings:
        accepted = {
            key: check.model_copy(update={"outcome": "passed"}) if _value(check, "capability") in excepted_checks else check
            for key, check in (state.get("check_states") or {}).items()
        }
        gate_score = compute_release_risk_score({**state, "findings": open_findings, "check_states": accepted})

    # 1. Workflow failure / abort check
    if state.get("phase") == "failed":
        reasons.append("Workflow execution halted due to approval rejection, timeout, or fatal infrastructure error.")
        return PolicyEvaluationResult(
            verdict="fail",
            profile_name=profile.name,
            reasons=reasons,
            risk_score=risk_score,
            policy_compliance={"workflow_healthy": False},
        )

    # 2. Real vs Mock Execution Enforcement
    metadata = state.get("metadata") or {}
    audit_report = metadata.get("audit_report") or metadata.get("evidence_audit_report")
    has_mock = (
        (audit_report or {}).get("has_mock_checks")
        or (audit_report or {}).get("has_mock_evidence")
        or state.get("execution_mode") == "mock_execution"
        or any(_value(c, "execution_mode") == "mock_execution" for c in state.get("check_states", {}).values())
    )
    if has_mock:
        compliance["real_execution_verified"] = False
        failed_reasons.append("Mock execution detected during a real assessment.")
    else:
        compliance["real_execution_verified"] = True

    # 3. Evidence Audit Integrity. Missing evidence is unknown, never a successful audit.
    if audit_report is None or audit_report.get("audit_passed") is not True:
        compliance["evidence_audit_passed"] = False
        nothing_collected = audit_report is not None and audit_report.get("audited_artifacts_count") == 0
        if audit_report is None or "audit_passed" not in audit_report or nothing_collected:
            incomplete_reasons.append("Evidence audit is missing or has no final result.")
        else:
            failed_reasons.append("Independent evidence audit failed.")
    else:
        artifacts = audit_report.get("audited_artifacts_count")
        verified = audit_report.get("verified_hashes_count")
        provenance = state.get("evidence_provenance") or {}
        if not isinstance(artifacts, int) or artifacts < 1 or not provenance:
            compliance["evidence_present"] = False
            incomplete_reasons.append("No retrievable evidence artifacts were audited.")
        elif not isinstance(verified, int):
            compliance["evidence_hashes_verified"] = False
            incomplete_reasons.append("Evidence audit did not report a verified artifact count.")
        elif verified != artifacts or verified != len(provenance):
            compliance["evidence_hashes_verified"] = False
            failed_reasons.append("Evidence audit counts do not match the available provenance records.")
        else:
            compliance["evidence_present"] = True
            compliance["evidence_hashes_verified"] = True
            compliance["evidence_audit_passed"] = True

    # 4. Critical & High Findings Limits
    findings = open_findings
    crit_cnt = sum(1 for f in findings if _value(f, "severity") == "critical")
    high_cnt = sum(1 for f in findings if _value(f, "severity") == "high")

    if crit_cnt > profile.max_critical_findings:
        compliance["critical_findings_within_limit"] = False
        failed_reasons.append(f"Critical findings ({crit_cnt}) exceed the policy limit ({profile.max_critical_findings}).")
    else:
        compliance["critical_findings_within_limit"] = True

    if high_cnt > profile.max_high_findings:
        compliance["high_findings_within_limit"] = False
        failed_reasons.append(f"High findings ({high_cnt}) exceed the policy limit ({profile.max_high_findings}).")
    else:
        compliance["high_findings_within_limit"] = True

    # 5. Failed Checks Check
    check_states = state.get("check_states") or {}
    configured = metadata.get("mandatory_checks")
    mandatory_checks = list(dict.fromkeys(str(c).strip() for c in (configured or []) if str(c).strip()))
    if not mandatory_checks and not configured:
        mandatory_checks = list(dict.fromkeys(str(_value(c, "capability", "")).strip() for c in check_states.values() if _value(c, "capability")))
    if not mandatory_checks:
        compliance["mandatory_checks_configured"] = False
        failed_reasons.append("No mandatory checks are configured for this assessment.")
    else:
        compliance["mandatory_checks_configured"] = True

    # Do not issue an eligible decision until source and built artifact identities are present.
    binding = metadata.get("release_binding") or {}
    required_identity = ("organization_id", "project_id", "source_snapshot_digest", "artifact_digest")
    missing_binding = [name for name in required_identity if not binding.get(name)]
    invalid_digests = [
        name for name in ("source_snapshot_digest", "artifact_digest")
        if binding.get(name) and not re.fullmatch(r"[A-Fa-f0-9]{64}", str(binding[name]))
    ]
    if missing_binding:
        compliance["release_identity_complete"] = False
        incomplete_reasons.append("Release source/artifact identity is incomplete: " + ", ".join(missing_binding) + ".")
    elif invalid_digests:
        compliance["release_identity_complete"] = False
        failed_reasons.append("Release identity contains an invalid SHA-256 digest: " + ", ".join(invalid_digests) + ".")
    else:
        compliance["release_identity_complete"] = True

    missing: list[str] = []
    failed_checks: list[str] = []
    incomplete_checks: list[str] = []
    for capability in mandatory_checks:
        matching = [c for c in check_states.values() if _value(c, "capability") == capability]
        if not matching:
            missing.append(capability)
            continue
        for check in matching:
            status_value = _value(check, "status")
            outcome = _value(check, "outcome")
            if outcome == "not-passed" and status_value in ("done", "completed") and capability in excepted_checks:
                continue
            if outcome == "not-passed" or status_value in ("failed", "error"):
                failed_checks.append(capability)
            elif status_value == "skipped" or outcome == "not-run" or status_value in ("blocked", "cancelled"):
                incomplete_checks.append(capability)
            elif outcome != "passed" or status_value not in ("done", "completed"):
                incomplete_checks.append(capability)

    if failed_checks:
        compliance["all_checks_passed"] = False
        failed_reasons.append("Mandatory checks failed: " + ", ".join(sorted(set(failed_checks))[:10]) + ".")
    else:
        compliance["all_checks_passed"] = True
    if missing:
        compliance["mandatory_checks_present"] = False
        incomplete_reasons.append("Mandatory checks were not executed: " + ", ".join(sorted(set(missing))[:10]) + ".")
    else:
        compliance["mandatory_checks_present"] = True
    if incomplete_checks:
        compliance["mandatory_checks_complete"] = False
        incomplete_reasons.append("Mandatory checks are skipped, blocked, or incomplete: " + ", ".join(sorted(set(incomplete_checks))[:10]) + ".")
    else:
        compliance["mandatory_checks_complete"] = True

    evidence_records = (state.get("evidence_provenance") or {}).values()
    evidence_capabilities: set[str] = set()
    evidence_check_ids: set[str] = set()
    for artifact in evidence_records:
        artifact_meta = _value(artifact, "metadata", {}) or {}
        capability = artifact_meta.get("capability")
        if capability:
            evidence_capabilities.add(str(capability))
        evidence_capabilities.update(str(c) for c in artifact_meta.get("capabilities", []))
        source_check_id = _value(artifact, "source_check_id")
        if source_check_id:
            evidence_check_ids.add(str(source_check_id))
    no_evidence_for = [
        capability for capability in mandatory_checks
        if not any(
            _value(check, "capability") == capability
            and (str(_value(check, "check_execution_id")) in evidence_check_ids or capability in evidence_capabilities)
            for check in check_states.values()
        )
    ]
    if no_evidence_for:
        compliance["mandatory_check_evidence_present"] = False
        incomplete_reasons.append("Mandatory checks have no linked evidence: " + ", ".join(sorted(set(no_evidence_for))[:10]) + ".")
    elif mandatory_checks:
        compliance["mandatory_check_evidence_present"] = True

    selected_domains = state.get("selected_domains") or []
    for domain in selected_domains:
        if not any(_value(c, "subgraph") == domain for c in check_states.values()):
            compliance[f"domain_{domain}_has_checks"] = False
            incomplete_reasons.append(f"Selected {domain} assessment domain produced no check records.")

    # 6. Sandbox readiness is an execution precondition, not a score adjustment.
    requires_runtime = bool(set(mandatory_checks) & {"ui", "api", "performance", "deployment"})
    if requires_runtime or (profile.require_sandbox_healthy and ("qa" in selected_domains or "devops" in selected_domains)):
        sandbox = state.get("sandbox")
        sandbox_status = _value(sandbox, "status") if sandbox is not None else None
        if sandbox_status != "ready":
            compliance["sandbox_healthy"] = False
            reason = f"Sandbox is '{sandbox_status or 'missing'}'; a healthy ready target is required."
            (failed_reasons if sandbox_status == "sandbox_health_failed" else incomplete_reasons).append(reason)
        else:
            compliance["sandbox_healthy"] = True

    # A score threshold is meaningful only after required checks and evidence are complete.
    if not incomplete_reasons and not failed_reasons:
        if gate_score.composite_score < profile.min_composite_score:
            compliance["min_score_satisfied"] = False
            failed_reasons.append(
                f"Release confidence score ({gate_score.composite_score:.1f}/100) is below {profile.name} threshold ({profile.min_composite_score:.1f})."
            )
        else:
            compliance["min_score_satisfied"] = True

    # Incomplete information takes precedence over a score: it cannot justify eligibility.
    if failed_reasons:
        verdict: Literal["pass", "fail", "inconclusive"] = "fail"
        reasons.extend(failed_reasons)
        reasons.extend(incomplete_reasons)
    elif incomplete_reasons:
        verdict = "inconclusive"
        reasons.extend(incomplete_reasons)
    else:
        verdict = "pass"
        if excepted_findings:
            reasons.append(f"{len(excepted_findings)} finding(s) accepted under approved, time-limited exceptions.")
        reasons.append(f"All mandatory checks and release gates passed under {profile.name} policy (grade {risk_score.grade}).")

    return PolicyEvaluationResult(
        verdict=verdict,
        profile_name=profile.name,
        reasons=reasons,
        risk_score=risk_score,
        policy_compliance=compliance,
        policy_version=POLICY_VERSION,
    )
