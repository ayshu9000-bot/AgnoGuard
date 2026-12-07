"""Threat Modelling Agent (SEC25): trust boundaries, assets and STRIDE threats from the product's source."""

from typing import Literal

from pydantic import BaseModel, Field

from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ModelProvider
from ..tools.base import ToolExecutorProtocol
from . import _evidence
from ._helpers import run_structured_agent


class ThreatItem(BaseModel):
    id: str = Field(max_length=24)
    stride: Literal["Spoofing", "Tampering", "Repudiation", "Information Disclosure", "Denial of Service", "Elevation of Privilege"]
    severity: Literal["critical", "high", "medium", "low"]
    component: str = Field(max_length=200)
    evidence: str = Field(min_length=1, max_length=300)  # file:line this rests on
    attack_path: str = Field(max_length=600)
    mitigation: str = Field(max_length=600)


class ThreatModelInputParams(BaseModel):
    focus: str = Field(default="", max_length=300)


class ThreatModelOutputResult(BaseModel):
    trust_boundaries: list[str] = Field(default_factory=list, max_length=20)
    assets: list[str] = Field(default_factory=list, max_length=20)
    threats: list[ThreatItem] = Field(default_factory=list, max_length=30)
    summary: str = Field(min_length=1, max_length=1000)
    files_reviewed: list[str] = Field(default_factory=list)


class ThreatModellingAgent(AgentBase):
    definition = AgentDefinition(
        id="threat-modelling",
        name="Threat Modelling Agent",
        category="security",
        summary="Maps trust boundaries, assets and STRIDE threats from the source (SEC25).",
        rule="Read-only. Advisory. Never probes anything and never changes a result.",
        system_prompt=(
            "You are AgnoGuard's Threat Modelling Agent. Identify trust boundaries, assets and STRIDE threats "
            "only from the evidence given. Every threat cites the file and line it rests on. Do not invent components."
        ),
    )

    def input_schema(self) -> type[BaseModel]:
        return ThreatModelInputParams

    def output_schema(self) -> type[BaseModel]:
        return ThreatModelOutputResult

    def run(self, ctx: ExecutionContext, tools: ToolExecutorProtocol, model: ModelProvider, inp: AgentInput) -> AgentOutput:
        ctx.check_cancelled()
        files, problem = _evidence.need_source(ctx)
        if problem:
            return problem
        code, used = _evidence.excerpts(files, _evidence.SECURITY_LINES)
        if not code:
            return _evidence.blocked("NO_EVIDENCE", f"No entry points, auth or data access found in {len(files)} files, so no threat model was made.")
        prompt = (
            "Return ONLY JSON: {\"trust_boundaries\": [str], \"assets\": [str], \"threats\": [{\"id\": \"TM-01\", "
            "\"stride\": \"Spoofing|Tampering|Repudiation|Information Disclosure|Denial of Service|Elevation of Privilege\", "
            "\"severity\": \"critical|high|medium|low\", \"component\": str, \"evidence\": \"file:line\", \"attack_path\": str, \"mitigation\": str}], "
            "\"summary\": str}. At most 12 threats.\n"
            f"{_evidence.UNTRUSTED_NOTE}\nFocus asked by the owner: {inp.params.get('focus') or 'none'}\n"
            + _evidence.fenced(f"Stack: {ctx.discovery.get('applicationType')} {ctx.discovery.get('frameworks')}\n{code}")
        )
        output = run_structured_agent(
            ctx=ctx, model=model, inp=inp, system_prompt=self.definition.system_prompt, user_prompt=prompt,
            schema=ThreatModelOutputResult, summary_fn=lambda r: r.summary, default_max_tokens=3000,
        )
        if output.status == "completed":
            output.result["files_reviewed"] = used  # set by code, not by the model
        return output
