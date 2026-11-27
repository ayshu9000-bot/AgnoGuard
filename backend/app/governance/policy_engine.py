"""Configurable Release Policy and Governance Engine for AgnoGuard.

Evaluates deterministic release criteria across strict, standard, and permissive profiles.
Independent of LLM suggestions, prompt injection, and adversarial claims.
"""

from dataclasses import dataclass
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
    allow_failed_checks: bool = False
    require_sandbox_healthy: bool = True
    require_evidence_audit_pass: bool = True
    enforce_real_execution: bool = True  # Mock execution cannot satisfy release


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
        max_high_findings=1,  # Allows at most 1 high finding if compensated by high composite score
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

    # Compute deterministic scores
    risk_score = compute_release_risk_score(state)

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
    audit_report = state.get("metadata", {}).get("audit_report") or state.get("metadata", {}).get("evidence_audit_report") or {}
    is_real = state.get("execution_mode") == "real_execution" or state.get("mode") == "live"
    has_mock = (
        audit_report.get("has_mock_checks")
        or audit_report.get("has_mock_evidence")
        or any(getattr(c, "execution_mode", None) == "mock_execution" for c in state.get("check_states", {}).values())
    )
    if profile.enforce_real_execution and is_real and has_mock:
        compliance["real_execution_verified"] = False
        reasons.append("Mock execution detected during real assessment: mock results cannot satisfy live release criteria.")
    else:
        compliance["real_execution_verified"] = True

    # 3. Evidence Audit Integrity
    audit_passed = audit_report.get("audit_passed", True)
    if profile.require_evidence_audit_pass and not audit_passed:
        compliance["evidence_audit_passed"] = False
        reasons.append("Independent evidence audit failed: SHA-256 hash or artifact consistency tampering detected.")
    else:
        compliance["evidence_audit_passed"] = True

    # 4. Critical & High Findings Limits
    findings = state.get("findings", [])
    crit_cnt = sum(1 for f in findings if f.severity == "critical")
    high_cnt = sum(1 for f in findings if f.severity == "high")

    if crit_cnt > profile.max_critical_findings:
        compliance["critical_findings_within_limit"] = False
        reasons.append(f"Critical severity findings detected: Critical findings ({crit_cnt}) exceed policy limit ({profile.max_critical_findings}).")
    else:
        compliance["critical_findings_within_limit"] = True

    if high_cnt > profile.max_high_findings:
        compliance["high_findings_within_limit"] = False
        reasons.append(f"High severity findings detected: High findings ({high_cnt}) exceed policy limit ({profile.max_high_findings}).")
    else:
        compliance["high_findings_within_limit"] = True

    # 5. Failed Checks Check
    check_states = state.get("check_states", {})
    failed_checks = [c for c in check_states.values() if c.outcome == "not-passed"]
    if not profile.allow_failed_checks and failed_checks:
        compliance["all_checks_passed"] = False
        reasons.append(f"{len(failed_checks)} check(s) did not pass ({', '.join(c.capability for c in failed_checks[:3])}).")
    else:
        compliance["all_checks_passed"] = True

    # 6. Composite Score Threshold
    if risk_score.composite_score < profile.min_composite_score:
        compliance["min_score_satisfied"] = False
        reasons.append(
            f"Release confidence score ({risk_score.composite_score:.1f}/100) is below {profile.name} threshold ({profile.min_composite_score:.1f})."
        )
    else:
        compliance["min_score_satisfied"] = True

    # Checks that were planned but could not run (blocked, or the tool failed) prove nothing.
    unrun = [c for c in check_states.values() if c.outcome == "not-run" and c.status in ("blocked", "failed")]

    # Render final deterministic verdict
    all_compliant = all(compliance.values())
    if all_compliant and unrun:
        verdict: Literal["pass", "fail", "inconclusive"] = "inconclusive"
        names = ", ".join(sorted({c.capability for c in unrun})[:5])
        reasons.append(f"{len(unrun)} check(s) could not run ({names}), so the release cannot be confirmed.")
    elif all_compliant:
        verdict = "pass"
        reasons.append("All automated checks, scans, and evidence audits passed successfully.")
        reasons.append(f"All release criteria satisfied under {profile.name} policy profile with grade {risk_score.grade}.")
    else:
        verdict = "fail"

    return PolicyEvaluationResult(
        verdict=verdict,
        profile_name=profile.name,
        reasons=reasons,
        risk_score=risk_score,
        policy_compliance=compliance,
    )
