"""Reachability Agent (exploit validation by code review): is a reported finding reachable from an entry point?"""

from typing import Literal

from pydantic import BaseModel, Field

from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ModelProvider
from ..tools.base import ToolExecutorProtocol
from . import _evidence
from ._helpers import run_structured_agent

BATCH = 20


class ReachabilityVerdict(BaseModel):
    finding: int  # the number of the finding in the list given
    reachable: Literal["likely", "unlikely", "unknown"]
    confidence: Literal["high", "medium", "low"]
    evidence_path: str = Field(default="", max_length=400)
    rationale: str = Field(max_length=600)
    finding_name: str = Field(default="", max_length=300)
    severity: str = Field(default="", max_length=20)


class ReachabilityInputParams(BaseModel):
    offset: int = Field(default=0, ge=0, description="Skip this many findings (they are checked 20 at a time).")


class ReachabilityOutputResult(BaseModel):
    verdicts: list[ReachabilityVerdict] = Field(default_factory=list, max_length=BATCH)
    summary: str = Field(min_length=1, max_length=1000)
    total_findings: int = 0
    checked_count: int = 0


class ReachabilityAgent(AgentBase):
    definition = AgentDefinition(
        id="reachability",
        name="Reachability Agent",
        category="security",
        summary="Reads the code to judge whether reported vulnerabilities are reachable.",
        rule="Adds a note. Never changes or hides a severity. Code review only: nothing is exploited.",
        inspired_by="Amazon Inspector",
        system_prompt=(
            "You are AgnoGuard's Reachability Agent. For each scanner finding, judge from the code shown whether it "
            "is reachable from an exposed entry point. Answer unknown when the code shown does not settle it."
        ),
    )

    def input_schema(self) -> type[BaseModel]:
        return ReachabilityInputParams

    def output_schema(self) -> type[BaseModel]:
        return ReachabilityOutputResult

    def run(self, ctx: ExecutionContext, tools: ToolExecutorProtocol, model: ModelProvider, inp: AgentInput) -> AgentOutput:
        ctx.check_cancelled()
        files, problem = _evidence.need_source(ctx)
        if problem:
            return problem
        findings = list(getattr(ctx.product_snapshot, "security_findings", []))
        offset = int(inp.params.get("offset") or 0)
        batch = findings[offset : offset + BATCH]
        if not batch:
            return _evidence.blocked("NO_FINDINGS", "No security findings to check. Run the Security check first." if not findings else "No findings left after that offset.")
        listed = "\n".join(f"{i}. [{f['severity']}] {f['name']} {f['code']}: {f['description'][:300]}" for i, f in enumerate(batch, 1))
        code, _used = _evidence.excerpts(files, _evidence.SECURITY_LINES)
        prompt = (
            "Return ONLY JSON: {\"verdicts\": [{\"finding\": 1, \"reachable\": \"likely|unlikely|unknown\", \"confidence\": \"high|medium|low\", "
            "\"evidence_path\": \"file:line -> file:line\", \"rationale\": str}], \"summary\": str}.\n"
            f"{_evidence.UNTRUSTED_NOTE}\n" + _evidence.fenced(f"Findings:\n{listed}\n\nCode:\n{code}")
        )
        output = run_structured_agent(
            ctx=ctx, model=model, inp=inp, system_prompt=self.definition.system_prompt, user_prompt=prompt,
            schema=ReachabilityOutputResult, summary_fn=lambda r: r.summary, default_max_tokens=3000,
        )
        if output.status == "completed":
            verdicts = []
            for v in output.result["verdicts"]:
                if 1 <= v["finding"] <= len(batch):  # name and severity come from the scanner, never the model
                    source = batch[v["finding"] - 1]
                    verdicts.append({**v, "finding_name": source["name"], "severity": source["severity"]})
            output.result.update(verdicts=verdicts, total_findings=len(findings), checked_count=len(verdicts))
        return output
