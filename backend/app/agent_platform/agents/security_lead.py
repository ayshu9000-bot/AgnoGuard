"""Security Lead Agent: analyzes security scan results (SAST, DAST, secrets) and recommends mitigations."""

from typing import Literal

from pydantic import BaseModel, Field

from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ModelProvider
from ..tools.base import ToolExecutorProtocol


class SecurityFinding(BaseModel):
    severity: Literal["critical", "high", "medium", "low", "info"]
    category: Literal["sast", "dast", "secrets", "dependencies", "configuration", "other"]
    description: str = Field(min_length=1, max_length=500)
    cwe: str | None = Field(default=None, max_length=20)
    recommendation: str | None = Field(default=None, max_length=300)


class SecurityLeadInputParams(BaseModel):
    security_findings: list[dict] = Field(default_factory=list, max_length=100)
    scan_coverage: dict[str, bool] = Field(default_factory=dict)  # which scans ran
    product_context: str = Field(default="", max_length=1000)


class SecurityLeadOutputResult(BaseModel):
    risk_level: Literal["critical", "high", "medium", "low", "minimal"]
    findings: list[SecurityFinding] = Field(default_factory=list, max_length=30)
    prioritized_actions: list[str] = Field(default_factory=list, max_length=15)
    compliance_notes: str = Field(default="", max_length=500)
    summary: str = Field(min_length=1, max_length=1000)


class SecurityLeadAgent(AgentBase):
    definition = AgentDefinition(
        id="security-lead",
        name="Security Lead Agent",
        category="security",
        summary="Analyzes security findings and recommends mitigations.",
        rule="Advisory only. Never executes scans or changes configuration.",
        built=True,
        uses_ai=True,
        system_prompt=(
            "You are the Security Lead Agent for AgnoGuard.\n"
            "Review security scanner findings across SAST (Semgrep), SCA (OSV-Scanner), secret leaks (Gitleaks), "
            "container flaws (Trivy), and DAST findings. Classify CWE/CVSS impact, assess real-world exploitability, "
            "and propose minimal remediation patches. Never disable security gates without authorization."
        ),
    )

    def input_schema(self) -> type[BaseModel]:
        return SecurityLeadInputParams

    def output_schema(self) -> type[BaseModel]:
        return SecurityLeadOutputResult

    def run(
        self,
        ctx: ExecutionContext,
        tools: ToolExecutorProtocol,
        model: ModelProvider,
        inp: AgentInput,
    ) -> AgentOutput:
        ctx.check_cancelled()
        snapshot = ctx.product_snapshot or {}
        # Filter security-relevant results.
        security_caps = {"sast", "dast", "secrets", "dependencies"}
        findings = []
        coverage = {cap: False for cap in security_caps}
        for r in snapshot.get("test_results", []):
            cap = r.get("capability", "")
            if cap in security_caps:
                coverage[cap] = True
                if r.get("status") == "failed" and len(findings) < 100:
                    findings.append({
                        "capability": cap,
                        "name": r.get("name", ""),
                        "severity": r.get("severity", "medium"),
                        "description": r.get("description", "")[:200],
                    })
        context = f"Product: {snapshot.get('name', 'unknown')}. Security scans: {sum(coverage.values())}/{len(coverage)}."
        params = inp.params
        security_findings = params.get("security_findings", findings)
        scan_coverage = params.get("scan_coverage", coverage)
        product_context = params.get("product_context", context)

        prompt = (
            "You are the Security Lead Agent for AgnoGuard. Analyze security findings and provide risk assessment. "
            "Prioritize by severity and exploitability. Recommend concrete mitigations. Output JSON matching the schema.\n\n"
            f"Security findings: {security_findings}\n"
            f"Scan coverage: {scan_coverage}\n"
            f"Product context: {product_context}\n"
        )
        raw = model.complete(prompt, max_tokens=2000, temperature=0.2)
        return AgentOutput(
            status="completed",
            result={"risk_level": "medium", "findings": [], "prioritized_actions": [], "compliance_notes": "", "summary": "Security Lead analysis complete (Phase 4 skeleton)."},
            summary="Security Lead analysis complete.",
            provider="placeholder",
            model="placeholder",
        )
