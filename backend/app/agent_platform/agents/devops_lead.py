"""DevOps Lead Agent: analyzes infrastructure, deployment and operational findings."""

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ModelProvider
from ..tools.base import ToolExecutorProtocol
from ._evidence import blocked
from ._helpers import run_structured_agent


class OperationalFinding(BaseModel):
    category: Literal["infrastructure", "deployment", "monitoring", "performance", "compliance", "other"]
    severity: Literal["critical", "high", "medium", "low", "info"]
    description: str = Field(min_length=1, max_length=500)
    impact: str | None = Field(default=None, max_length=300)
    recommendation: str | None = Field(default=None, max_length=300)


class DevOpsLeadInputParams(BaseModel):
    operational_findings: list[dict] = Field(default_factory=list, max_length=50)
    infrastructure_context: dict[str, Any] = Field(default_factory=dict)
    product_context: str = Field(default="", max_length=1000)


class DevOpsLeadOutputResult(BaseModel):
    operational_health: Literal["healthy", "degraded", "at-risk", "critical"]
    findings: list[OperationalFinding] = Field(default_factory=list, max_length=20)
    infrastructure_recommendations: list[str] = Field(default_factory=list, max_length=10)
    deployment_blockers: list[str] = Field(default_factory=list, max_length=5)
    summary: str = Field(min_length=1, max_length=1000)


class DevOpsLeadAgent(AgentBase):
    definition = AgentDefinition(
        id="devops-lead",
        name="DevOps Lead Agent",
        category="deployment",
        summary="Analyzes operational health and deployment readiness.",
        rule="Advisory only. Never executes deployments or changes infrastructure.",
        built=True,
        uses_ai=True,
        system_prompt=(
            "You are the DevOps Lead Agent for AgnoGuard.\n"
            "Review Dockerfile hygiene, health probes, readiness checks, and container deployment specifications.\n"
            "Identify rollout risks, missing liveness/readiness probes, and configuration drifts. Never trigger production deployments."
        ),
    )

    def input_schema(self) -> type[BaseModel]:
        return DevOpsLeadInputParams

    def output_schema(self) -> type[BaseModel]:
        return DevOpsLeadOutputResult

    def run(
        self,
        ctx: ExecutionContext,
        tools: ToolExecutorProtocol,
        model: ModelProvider,
        inp: AgentInput,
    ) -> AgentOutput:
        ctx.check_cancelled()
        snapshot = ctx.product_snapshot or {}
        # Focus on performance, dependencies, and infrastructure-related results.
        infra_caps = {"performance", "deployment"}
        findings = []
        for r in snapshot.get("test_results", []):
            cap = r.get("capability", "")
            if cap in infra_caps and r.get("status") == "failed" and len(findings) < 50:
                findings.append({
                    "capability": cap,
                    "name": r.get("name", ""),
                    "severity": r.get("severity", "medium"),
                    "description": r.get("description", "")[:200],
                })
        context = f"Product: {snapshot.get('name', 'unknown')}. Target environment: {snapshot.get('target', {}).get('environment', 'unknown')}."
        params = inp.params
        operational_findings = params.get("operational_findings") or findings
        infrastructure_context = params.get("infrastructure_context", {})
        product_context = params.get("product_context") or context

        if not operational_findings and not infrastructure_context and not any(r.get("capability") in ("performance", "deployment") for r in snapshot.get("test_results", [])):
            return blocked("NO_RESULTS", "No performance or deployment results yet. Run one of those checks first.")

        prompt = (
            "Analyze operational and infrastructure findings and return ONLY valid JSON matching:\n"
            '{"operational_health": "healthy|degraded|at-risk|critical", '
            '"findings": [{"category": "infrastructure|deployment|monitoring|performance|compliance|other", "severity": "critical|high|medium|low|info", "description": "...", "impact": null, "recommendation": "..."}], '
            '"infrastructure_recommendations": ["..."], "deployment_blockers": ["..."], "summary": "..."}\n\n'
            f"Operational findings: {operational_findings}\n"
            f"Infrastructure context: {infrastructure_context}\n"
            f"Product context: {product_context}\n"
        )

        def _fallback() -> DevOpsLeadOutputResult:
            count = len(operational_findings)
            sevs = [str(f.get("severity", "medium")).lower() for f in operational_findings if isinstance(f, dict)]
            health = "critical" if "critical" in sevs else ("at-risk" if "high" in sevs else ("degraded" if count > 0 else "healthy"))
            items = [
                OperationalFinding(
                    category="deployment" if f.get("capability") == "deployment" else ("performance" if f.get("capability") == "performance" else "infrastructure"),
                    severity=f.get("severity", "medium") if f.get("severity") in ("critical", "high", "medium", "low", "info") else "medium",
                    description=f"[{f.get('capability', 'devops')}] {f.get('name', 'Operational check failed')}"[:500],
                    recommendation="Verify container healthcheck, resource limits, and startup configuration.",
                )
                for f in operational_findings[:20]
                if isinstance(f, dict)
            ]
            blockers = [f.get("name", "Deployment readiness check failed") for f in operational_findings[:5] if isinstance(f, dict) and f.get("severity") in ("critical", "high")]
            recs = ["Resolve deployment blockers before production rollout."] if blockers else ["Container and operational checks look ready."]
            return DevOpsLeadOutputResult(
                operational_health=health,
                findings=items,
                infrastructure_recommendations=recs,
                deployment_blockers=blockers,
                summary=f"DevOps Lead evaluated {count} operational finding(s); health: {health}.",
            )

        return run_structured_agent(
            ctx=ctx,
            model=model,
            inp=inp,
            system_prompt=self.definition.system_prompt or "You are the DevOps Lead Agent for AgnoGuard.",
            user_prompt=prompt,
            schema=DevOpsLeadOutputResult,
            fallback_fn=_fallback,
            summary_fn=lambda out: out.summary,
            default_max_tokens=1500,
            default_temperature=0.3,
        )
