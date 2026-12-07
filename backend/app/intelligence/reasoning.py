"""Autonomous Engineering Reasoning for QA, Security, and DevOps Organizations.

Provides deep, grounded analysis of test failures, multi-tool security correlation,
and operational / build diagnostics using the provider-independent intelligence layer.
"""

import logging
from typing import Any
from pydantic import BaseModel, Field

from .intelligence_service import intelligence_service
from ..orchestration.schemas.state_schemas import FindingRecord

log = logging.getLogger(__name__)


# ── QA Reasoning Models ───────────────────────────────────────────────────────


class QAFailureAnalysis(BaseModel):
    test_target: str = ""
    probable_root_cause: str = "Unspecified test failure"
    impact_scope: str = "Component under test"
    is_infrastructure_fault: bool = False
    suggested_remediation_summary: str = ""


def analyze_qa_failure(
    test_output_text: str,
    test_name: str = "unknown_test",
    run_id: str | None = None,
) -> QAFailureAnalysis:
    """Analyzes test failure logs to deduce root cause, differentiating infra failures from test bugs."""
    clean_logs = test_output_text.strip()[:4000] if test_output_text else ""
    
    # Deterministic heuristics fallback
    is_infra = False
    root_cause = "Assertion error or unexpected test failure"
    if any(h in clean_logs.lower() for h in ["connection refused", "port already in use", "timeout connecting to host"]):
        is_infra = True
        root_cause = "Infrastructure or target environment unreachable"
    elif "no module named" in clean_logs.lower() or "modulenotfounderror" in clean_logs.lower():
        is_infra = True
        root_cause = "Missing Python dependency in test execution environment"
    elif "assertionerror" in clean_logs.lower():
        root_cause = "Assertion failure: expected output did not match actual response"

    fallback = QAFailureAnalysis(
        test_target=test_name,
        probable_root_cause=root_cause,
        impact_scope=f"Target {test_name}",
        is_infrastructure_fault=is_infra,
        suggested_remediation_summary="Inspect failing assertions and application stack trace.",
    )

    try:
        task_prompt = (
            f"Analyze the following failing test execution output for '{test_name}'. "
            "Deduce the probable root cause, impact scope, whether it is an infrastructure or environment failure, "
            "and a suggested remediation summary. Output valid JSON matching QAFailureAnalysis."
        )
        analyzed, _ = intelligence_service.ask_structured(
            task_prompt=task_prompt,
            schema=QAFailureAnalysis,
            untrusted_context={"test_name": test_name, "logs": clean_logs},
            run_id=run_id,
        )
        if not analyzed.test_target:
            analyzed.test_target = test_name
        if analyzed.probable_root_cause in ("Unspecified test failure", "") and fallback.probable_root_cause != "Unspecified test failure":
            analyzed.probable_root_cause = fallback.probable_root_cause
        if analyzed.impact_scope in ("Component under test", "") and fallback.impact_scope != "Component under test":
            analyzed.impact_scope = fallback.impact_scope
        if not analyzed.is_infrastructure_fault and fallback.is_infrastructure_fault:
            analyzed.is_infrastructure_fault = fallback.is_infrastructure_fault
        if not analyzed.suggested_remediation_summary and fallback.suggested_remediation_summary:
            analyzed.suggested_remediation_summary = fallback.suggested_remediation_summary
        return analyzed
    except Exception as exc:
        log.warning("QA failure reasoning fell back to heuristic: %s", exc)
        return fallback


# ── Security Correlation Models ──────────────────────────────────────────────


class ThreatCorrelationItem(BaseModel):
    finding_fingerprints: list[str] = Field(default_factory=list)
    correlation_type: str = "isolated"  # e.g., "secret_leak_plus_endpoint", "cve_dependency_in_code_path", "isolated"
    composite_risk_score: float = Field(ge=0.0, le=10.0, default=5.0)
    exploitability_assessment: str = "Theoretical vulnerability identified"
    threat_vector_summary: str = ""


class SecurityIntelligenceReport(BaseModel):
    overall_threat_level: str = "low"  # critical, high, medium, low
    correlated_threats: list[ThreatCorrelationItem] = Field(default_factory=list)
    attack_surface_summary: str = "Security checks completed."


def correlate_security_findings(
    findings: list[FindingRecord],
    run_id: str | None = None,
) -> SecurityIntelligenceReport:
    """Correlates multiple security findings across Semgrep, Gitleaks, OSV, and ZAP to detect attack paths."""
    if not findings:
        return SecurityIntelligenceReport(
            overall_threat_level="low",
            correlated_threats=[],
            attack_surface_summary="No security findings detected across scanner suite.",
        )

    has_critical = any(f.severity == "critical" for f in findings)
    has_high = any(f.severity == "high" for f in findings)
    threat_level = "critical" if has_critical else ("high" if has_high else "medium")

    # Base heuristic correlation
    base_threats = []
    secret_findings = [f for f in findings if getattr(f, "category", "") == "secret" or "secret" in f.title.lower() or f.source in ("gitleaks", "trufflehog")]
    code_findings = [f for f in findings if getattr(f, "category", "") == "sast" or f.source in ("semgrep", "codeql")]

    if secret_findings:
        base_threats.append(ThreatCorrelationItem(
            finding_fingerprints=[f.fingerprint for f in secret_findings[:3]],
            correlation_type="credential_exposure",
            composite_risk_score=9.0 if has_critical else 7.5,
            exploitability_assessment="High: exposed secrets or credentials can be used directly by attackers.",
            threat_vector_summary="Hardcoded or leaked credentials detected in repository artifacts.",
        ))

    fallback = SecurityIntelligenceReport(
        overall_threat_level=threat_level,
        correlated_threats=base_threats,
        attack_surface_summary=f"Detected {len(findings)} security findings across codebase and dependencies.",
    )

    try:
        task_prompt = (
            "Analyze and cross-correlate these security findings. Detect potential multi-stage attack chains "
            "(e.g., secret exposure leading to API compromise), assess practical exploitability without active exploits, "
            "and formulate an overall threat level. Output valid JSON matching SecurityIntelligenceReport."
        )
        context = {
            "findings_count": len(findings),
            "findings": [
                {
                    "fingerprint": f.fingerprint,
                    "title": f.title,
                    "category": f.category,
                    "severity": f.severity,
                    "location": f.location,
                }
                for f in findings[:20]  # bound context size
            ]
        }
        report, _ = intelligence_service.ask_structured(
            task_prompt=task_prompt,
            schema=SecurityIntelligenceReport,
            untrusted_context=context,
            run_id=run_id,
        )
        if report.overall_threat_level == "low" and fallback.overall_threat_level != "low":
            report.overall_threat_level = fallback.overall_threat_level
        if not report.correlated_threats and fallback.correlated_threats:
            report.correlated_threats = fallback.correlated_threats
        return report
    except Exception as exc:
        log.warning("Security correlation fell back to heuristic: %s", exc)
        return fallback


# ── DevOps Diagnostics Models ────────────────────────────────────────────────


class DevOpsDiagnosticReport(BaseModel):
    operational_readiness_score: float = Field(ge=0.0, le=100.0, default=85.0)
    build_or_config_issues: list[str] = Field(default_factory=list)
    deployment_blockers: list[str] = Field(default_factory=list)
    container_security_risk: str = "low"  # low, medium, high
    operational_summary: str = "Operational readiness assessed."


def diagnose_devops_health(
    dockerfile_issues: list[str],
    readiness_details: list[str],
    run_id: str | None = None,
) -> DevOpsDiagnosticReport:
    """Diagnoses deployment blockers, container best-practice violations, and operational risk."""
    blockers = [d for d in readiness_details if "fail" in d.lower() or "error" in d.lower()]
    score = max(0.0, 100.0 - (len(blockers) * 25.0) - (len(dockerfile_issues) * 5.0))
    container_risk = "high" if any("root" in i.lower() or "latest" in i.lower() for i in dockerfile_issues) else "low"

    fallback = DevOpsDiagnosticReport(
        operational_readiness_score=score,
        build_or_config_issues=dockerfile_issues[:10],
        deployment_blockers=blockers[:5],
        container_security_risk=container_risk,
        operational_summary=f"Readiness score {score:.1f}/100 with {len(blockers)} blocking issues.",
    )

    try:
        task_prompt = (
            "Diagnose operational readiness and container best practices from the following Dockerfile issues "
            "and readiness check details. Return valid JSON matching DevOpsDiagnosticReport."
        )
        context = {
            "dockerfile_issues": dockerfile_issues[:15],
            "readiness_details": readiness_details[:15],
        }
        report, _ = intelligence_service.ask_structured(
            task_prompt=task_prompt,
            schema=DevOpsDiagnosticReport,
            untrusted_context=context,
            run_id=run_id,
        )
        if not report.deployment_blockers and fallback.deployment_blockers:
            report.deployment_blockers = fallback.deployment_blockers
        if not report.build_or_config_issues and fallback.build_or_config_issues:
            report.build_or_config_issues = fallback.build_or_config_issues
        if report.operational_readiness_score == 85.0 and fallback.operational_readiness_score != 85.0:
            report.operational_readiness_score = fallback.operational_readiness_score
        if report.container_security_risk == "low" and fallback.container_security_risk != "low":
            report.container_security_risk = fallback.container_security_risk
        return report
    except Exception as exc:
        log.warning("DevOps diagnostic fell back to heuristic: %s", exc)
        return fallback
