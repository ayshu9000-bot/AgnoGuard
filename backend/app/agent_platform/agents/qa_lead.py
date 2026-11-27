"""QA Lead Agent: interprets UI/API test results and recommends follow-up actions."""

from typing import Literal

from pydantic import BaseModel, Field

from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ModelProvider
from ..tools.base import ToolExecutorProtocol


class Finding(BaseModel):
    severity: Literal["critical", "high", "medium", "low", "info"]
    description: str = Field(min_length=1, max_length=500)
    recommendation: str | None = Field(default=None, max_length=300)


class QALeadInputParams(BaseModel):
    test_results_summary: dict[str, dict[str, int]] = Field(default_factory=dict)  # capability -> status counts
    failed_findings: list[dict] = Field(default_factory=list, max_length=50)
    product_context: str = Field(default="", max_length=1000)


class QALeadOutputResult(BaseModel):
    overall_quality: Literal["excellent", "good", "needs-work", "critical-issues"]
    findings: list[Finding] = Field(default_factory=list, max_length=20)
    recommended_actions: list[str] = Field(default_factory=list, max_length=10)
    summary: str = Field(min_length=1, max_length=1000)


class QALeadAgent(AgentBase):
    definition = AgentDefinition(
        id="qa-lead",
        name="QA Lead Agent",
        category="testing",
        summary="Interprets test results and recommends quality improvements.",
        rule="Advisory only. Analyzes results, never executes tests.",
        built=True,
        uses_ai=True,
        system_prompt=(
            "You are the QA Lead Agent for AgnoGuard.\n"
            "Analyze test execution logs, assertion failures, and stack traces to isolate root causes.\n"
            "Differentiate between environmental/infrastructure faults (network timeouts, connection refused, missing packages) "
            "and real code regression bugs. Identify missing edge-case test coverage and recommend targeted automated test journeys."
        ),
    )

    def input_schema(self) -> type[BaseModel]:
        return QALeadInputParams

    def output_schema(self) -> type[BaseModel]:
        return QALeadOutputResult

    def run(
        self,
        ctx: ExecutionContext,
        tools: ToolExecutorProtocol,
        model: ModelProvider,
        inp: AgentInput,
    ) -> AgentOutput:
        ctx.check_cancelled()
        snapshot = ctx.product_snapshot or {}
        # Aggregate test results by capability and status.
        results = snapshot.get("test_results", [])
        summary: dict[str, dict[str, int]] = {}
        failed = []
        for r in results:
            cap = r.get("capability", "unknown")
            status = r.get("status", "unknown")
            if cap not in summary:
                summary[cap] = {}
            summary[cap][status] = summary[cap].get(status, 0) + 1
            if status == "failed" and len(failed) < 50:
                failed.append({"capability": cap, "name": r.get("name", ""), "severity": r.get("severity", "medium")})
        context = f"Product: {snapshot.get('name', 'unknown')}. Checks: {len(snapshot.get('assessment', {}).get('checks', []))}."
        params = inp.params
        test_results_summary = params.get("test_results_summary", summary)
        failed_findings = params.get("failed_findings", failed)
        product_context = params.get("product_context", context)

        prompt = (
            "You are the QA Lead Agent for AgnoGuard. Analyze the test results and provide quality assessment. "
            "Be specific about issues and recommend concrete actions. Output JSON matching the schema.\n\n"
            f"Test results summary: {test_results_summary}\n"
            f"Failed findings: {failed_findings}\n"
            f"Product context: {product_context}\n"
        )
        raw = model.complete(prompt, max_tokens=1500, temperature=0.3)
        return AgentOutput(
            status="completed",
            result={"overall_quality": "needs-work", "findings": [], "recommended_actions": [], "summary": "QA Lead analysis complete (Phase 4 skeleton)."},
            summary="QA Lead analysis complete.",
            provider="placeholder",
            model="placeholder",
        )
