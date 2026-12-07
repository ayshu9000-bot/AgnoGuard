"""QA Lead Agent: interprets UI/API test results and recommends follow-up actions."""

from typing import Literal

from pydantic import BaseModel, Field

from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ModelProvider
from ..tools.base import ToolExecutorProtocol
from ._evidence import blocked
from ._helpers import run_structured_agent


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
        test_results_summary = params.get("test_results_summary") or summary
        failed_findings = params.get("failed_findings") or failed
        product_context = params.get("product_context") or context

        if not test_results_summary and not failed_findings:
            return blocked("NO_RESULTS", "No test results yet. Run a check first.")

        prompt = (
            "Analyze the test results and return ONLY valid JSON matching:\n"
            '{"overall_quality": "excellent|good|needs-work|critical-issues", '
            '"findings": [{"severity": "critical|high|medium|low|info", "description": "...", "recommendation": "..."}], '
            '"recommended_actions": ["..."], "summary": "..."}\n\n'
            f"Test results summary: {test_results_summary}\n"
            f"Failed findings: {failed_findings}\n"
            f"Product context: {product_context}\n"
        )

        def _fallback() -> QALeadOutputResult:
            fail_count = len(failed_findings)
            has_crit = any(f.get("severity") == "critical" for f in failed_findings if isinstance(f, dict))
            quality = "critical-issues" if has_crit else ("needs-work" if fail_count > 0 else "good")
            items = [
                Finding(
                    severity=f.get("severity", "medium") if f.get("severity") in ("critical", "high", "medium", "low", "info") else "medium",
                    description=f"[{f.get('capability', 'qa')}] {f.get('name', 'Test check failed')}"[:500],
                    recommendation="Inspect test logs and add regression coverage for this scenario.",
                )
                for f in failed_findings[:20]
                if isinstance(f, dict)
            ]
            actions = ["Review failed test assertions and re-run affected suites."] if fail_count else ["Maintain automated regression coverage."]
            return QALeadOutputResult(
                overall_quality=quality,
                findings=items,
                recommended_actions=actions,
                summary=f"QA Lead evaluated {len(results)} result(s): {fail_count} failed.",
            )

        return run_structured_agent(
            ctx=ctx,
            model=model,
            inp=inp,
            system_prompt=self.definition.system_prompt or "You are the QA Lead Agent for AgnoGuard.",
            user_prompt=prompt,
            schema=QALeadOutputResult,
            fallback_fn=_fallback,
            summary_fn=lambda out: out.summary,
            default_max_tokens=1500,
            default_temperature=0.3,
        )
