"""Deterministic Multi-Dimensional Risk Scoring Engine for AgnoGuard.

Computes mathematically reproducible confidence scores across QA, Security,
and DevOps organizations without reliance on non-deterministic LLMs.
"""

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

from ..orchestration.schemas.state_schemas import CheckStateRecord, FindingRecord
from ..orchestration.state import EngineeringState


class RiskScoreBreakdown(BaseModel):
    """Granular multi-dimensional score components and composite grade."""

    model_config = ConfigDict(extra="forbid")

    qa_score: float = Field(ge=0.0, le=100.0, description="QA test pass rate and reliability (0-100)")
    security_score: float = Field(ge=0.0, le=100.0, description="Security vulnerability score (0-100)")
    devops_score: float = Field(ge=0.0, le=100.0, description="DevOps operational readiness score (0-100)")
    composite_score: float = Field(ge=0.0, le=100.0, description="Weighted composite release score (0-100)")
    grade: Literal["A", "B", "C", "D", "F"]
    risk_level: Literal["critical", "high", "medium", "low", "minimal"]
    penalties: list[str] = Field(default_factory=list)


def compute_qa_score(check_states: dict[str, CheckStateRecord]) -> tuple[float, list[str]]:
    """Evaluates QA Organization checks (unit tests, API contracts, load tests, UI)."""
    qa_checks = [c for c in check_states.values() if c.subgraph == "qa"]
    if not qa_checks:
        return 0.0, ["No QA checks were configured or executed."]

    penalties = []
    evaluated = [c for c in qa_checks if c.outcome in ("passed", "not-passed")]
    if not evaluated:
        return 50.0, ["QA Organization checks incomplete or unexecuted."]

    passed = sum(1 for c in evaluated if c.outcome == "passed")
    base_ratio = passed / len(evaluated)
    score = base_ratio * 100.0

    failed_cnt = len(evaluated) - passed
    if failed_cnt > 0:
        penalties.append(f"{failed_cnt} QA check(s) did not pass.")

    blocked = [c for c in qa_checks if c.status == "blocked"]
    if blocked:
        score = max(0.0, score - (len(blocked) * 15.0))
        penalties.append(f"{len(blocked)} QA check(s) were blocked by environment or authorization.")

    return max(0.0, min(100.0, round(score, 1))), penalties


def compute_security_score(findings: list[FindingRecord]) -> tuple[float, list[str]]:
    """Evaluates Security Organization findings (Semgrep, Gitleaks, Trivy, OSV, ZAP)."""
    score = 100.0
    penalties = []

    crit_cnt = sum(1 for f in findings if f.severity == "critical")
    high_cnt = sum(1 for f in findings if f.severity == "high")
    med_cnt = sum(1 for f in findings if f.severity == "medium")
    low_cnt = sum(1 for f in findings if f.severity == "low")

    if crit_cnt > 0:
        deduction = crit_cnt * 35.0
        score -= deduction
        penalties.append(f"{crit_cnt} critical severity security finding(s) detected (-{deduction:.0f} pts).")

    if high_cnt > 0:
        deduction = high_cnt * 20.0
        score -= deduction
        penalties.append(f"{high_cnt} high severity security finding(s) detected (-{deduction:.0f} pts).")

    if med_cnt > 0:
        deduction = med_cnt * 7.0
        score -= deduction
        penalties.append(f"{med_cnt} medium severity security finding(s) detected (-{deduction:.0f} pts).")

    if low_cnt > 0:
        deduction = low_cnt * 2.0
        score -= deduction
        penalties.append(f"{low_cnt} low severity security finding(s) detected (-{deduction:.0f} pts).")

    return max(0.0, min(100.0, round(score, 1))), penalties


def compute_devops_score(state: EngineeringState) -> tuple[float, list[str]]:
    """Evaluates DevOps Organization checks (Dockerfile lint, health probes, readiness)."""
    score = 100.0
    penalties = []

    sandbox = state.get("sandbox")
    if sandbox:
        if sandbox.status == "sandbox_build_failed":
            score -= 40.0
            penalties.append("Sandbox build failed: application could not be containerized (-40 pts).")
        elif sandbox.status == "sandbox_health_failed":
            score -= 20.0
            penalties.append("Sandbox health probes failed: application port or health endpoint unreachable (-20 pts).")

    devops_checks = [c for c in state.get("check_states", {}).values() if c.subgraph == "devops"]
    for c in devops_checks:
        if c.outcome == "not-passed":
            score -= 20.0
            penalties.append(f"DevOps check {c.check_execution_id} failed: {c.detail or 'unspecified error'}.")

    findings = state.get("findings", [])
    hadolint_issues = [f for f in findings if f.source in ("hadolint", "deployment")]
    if hadolint_issues:
        deduction = min(len(hadolint_issues) * 5.0, 20.0)
        score -= deduction
        penalties.append(f"{len(hadolint_issues)} container/readiness issue(s) detected (-{deduction:.0f} pts).")

    return max(0.0, min(100.0, round(score, 1))), penalties


def compute_release_risk_score(state: EngineeringState) -> RiskScoreBreakdown:
    """Synthesizes an authoritative composite release score and risk grade."""
    check_states = state.get("check_states", {})
    findings = state.get("findings", [])

    qa_score, qa_penalties = compute_qa_score(check_states)
    sec_score, sec_penalties = compute_security_score(findings)
    dev_score, dev_penalties = compute_devops_score(state)

    # Score only the domains selected for this assessment. A domain that was not selected is
    # outside the score denominator; a selected domain with no checks is caught by policy.
    weights = {"qa": 0.35, "security": 0.45, "devops": 0.20}
    selected = state.get("selected_domains")
    if selected is None:
        selected = list(dict.fromkeys(c.subgraph for c in check_states.values()))
    active_weights = {domain: weight for domain, weight in weights.items() if domain in selected}
    if active_weights:
        denominator = sum(active_weights.values())
        composite = round(sum(active_weights[d] * {"qa": qa_score, "security": sec_score, "devops": dev_score}[d] for d in active_weights) / denominator, 1)
    else:
        composite = 0.0

    if composite >= 90.0 and sec_score >= 80.0 and qa_score >= 80.0:
        grade: Literal["A", "B", "C", "D", "F"] = "A"
        risk_level: Literal["critical", "high", "medium", "low", "minimal"] = "minimal"
    elif composite >= 80.0 and sec_score >= 70.0:
        grade = "B"
        risk_level = "low"
    elif composite >= 70.0:
        grade = "C"
        risk_level = "medium"
    elif composite >= 60.0:
        grade = "D"
        risk_level = "high"
    else:
        grade = "F"
        risk_level = "critical"

    # Critical security override: any critical finding forces risk_level to critical and grade <= C
    if any(f.severity == "critical" for f in findings):
        risk_level = "critical"
        if grade in ("A", "B"):
            grade = "C"

    all_penalties = qa_penalties + sec_penalties + dev_penalties

    return RiskScoreBreakdown(
        qa_score=qa_score,
        security_score=sec_score,
        devops_score=dev_score,
        composite_score=composite,
        grade=grade,
        risk_level=risk_level,
        penalties=all_penalties,
    )
