"""Security Lead Agent: analyzes security scan results (SAST, DAST, secrets) and recommends mitigations."""

from typing import Literal

from pydantic import BaseModel, Field

from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ModelProvider
from ..tools.base import ToolExecutorProtocol
from ._evidence import blocked
from ._helpers import run_structured_agent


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
        security_caps = {"security"}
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
        security_findings = params.get("security_findings") or findings
        scan_coverage = params.get("scan_coverage") or coverage
        product_context = params.get("product_context") or context

        if not security_findings and not any(scan_coverage.values()):
            return blocked("NO_RESULTS", "No security results yet. Run the Security check first.")

        prompt = (
            "Analyze the security findings and return ONLY valid JSON matching:\n"
            '{"risk_level": "critical|high|medium|low|minimal", '
            '"findings": [{"severity": "critical|high|medium|low|info", "category": "sast|dast|secrets|dependencies|configuration|other", "description": "...", "cwe": null, "recommendation": "..."}], '
            '"prioritized_actions": ["..."], "compliance_notes": "...", "summary": "..."}\n\n'
            f"Security findings: {security_findings}\n"
            f"Scan coverage: {scan_coverage}\n"
            f"Product context: {product_context}\n"
        )

        def _fallback() -> SecurityLeadOutputResult:
            sevs = [str(f.get("severity", "medium")).lower() for f in security_findings if isinstance(f, dict)]
            risk = "critical" if "critical" in sevs else ("high" if "high" in sevs else ("medium" if sevs else "low"))
            items = [
                SecurityFinding(
                    severity=f.get("severity", "medium") if f.get("severity") in ("critical", "high", "medium", "low", "info") else "medium",
                    category=f.get("capability", "other") if f.get("capability") in ("sast", "dast", "secrets", "dependencies", "configuration", "other") else "other",
                    description=f"[{f.get('capability', 'security')}] {f.get('name', 'Security issue')}: {f.get('description', '')}"[:500],
                    recommendation="Remediate vulnerability and re-run security scanners.",
                )
                for f in security_findings[:30]
                if isinstance(f, dict)
            ]
            actions = [f"Address {len(items)} security finding(s) starting with highest severity."] if items else ["No high-risk issues detected across scanned surfaces."]
            return SecurityLeadOutputResult(
                risk_level=risk,
                findings=items,
                prioritized_actions=actions,
                compliance_notes=f"Scans executed: {sum(1 for v in scan_coverage.values() if v)}/{len(scan_coverage)}.",
                summary=f"Security Lead assessed {len(security_findings)} finding(s); overall risk: {risk}.",
            )

        return run_structured_agent(
            ctx=ctx,
            model=model,
            inp=inp,
            system_prompt=self.definition.system_prompt or "You are the Security Lead Agent for AgnoGuard.",
            user_prompt=prompt,
            schema=SecurityLeadOutputResult,
            fallback_fn=_fallback,
            summary_fn=lambda out: out.summary,
            default_max_tokens=2000,
            default_temperature=0.2,
        )
