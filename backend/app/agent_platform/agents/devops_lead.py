"""DevOps Lead Agent: analyzes infrastructure, deployment and operational findings."""

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ModelProvider
from ..tools.base import ToolExecutorProtocol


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
        infra_caps = {"performance", "dependencies"}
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
        operational_findings = params.get("operational_findings", findings)
        infrastructure_context = params.get("infrastructure_context", {})
        product_context = params.get("product_context", context)

        prompt = (
            "You are the DevOps Lead Agent for AgnoGuard. Analyze operational and infrastructure findings. "
            "Assess deployment readiness and recommend improvements. Output JSON matching the schema.\n\n"
            f"Operational findings: {operational_findings}\n"
            f"Infrastructure context: {infrastructure_context}\n"
            f"Product context: {product_context}\n"
        )
        raw = model.complete(prompt, max_tokens=1500, temperature=0.3)
        return AgentOutput(
            status="completed",
            result={"operational_health": "healthy", "findings": [], "infrastructure_recommendations": [], "deployment_blockers": [], "summary": "DevOps Lead analysis complete (Phase 4 skeleton)."},
            summary="DevOps Lead analysis complete.",
            provider="placeholder",
            model="placeholder",
        )
