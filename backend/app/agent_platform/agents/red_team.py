"""Red Team Agent: plans attack paths from the source and the security findings. It sends no traffic.

Active probing of a running app is done by the security check's web scan (ZAP), with the owner's
approval. This agent never contacts a target, so nothing it lists is a confirmed exploit.
"""

from typing import Literal

from pydantic import BaseModel, Field

from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ModelProvider
from ..tools.base import ToolExecutorProtocol
from . import _evidence
from ._helpers import run_structured_agent


class AttackPath(BaseModel):
    id: str = Field(max_length=24)
    category: Literal["recon", "authentication", "authorization", "session", "injection", "file-handling", "business-logic", "configuration", "other"]
    severity: Literal["critical", "high", "medium", "low", "info"]
    title: str = Field(max_length=200)
    target: str = Field(max_length=300)  # route or component
    evidence: str = Field(min_length=1, max_length=300)  # file:line
    how_to_test: str = Field(max_length=600)
    remediation: str = Field(max_length=600)


class RedTeamInputParams(BaseModel):
    focus: str = Field(default="", max_length=300)


class RedTeamOutputResult(BaseModel):
    attack_surface: list[str] = Field(default_factory=list, max_length=30)
    attack_paths: list[AttackPath] = Field(default_factory=list, max_length=20)
    summary: str = Field(min_length=1, max_length=1000)
    validated: bool = False  # always false: nothing was executed
    files_reviewed: list[str] = Field(default_factory=list)


class RedTeamAgent(AgentBase):
    definition = AgentDefinition(
        id="red-team",
        name="Red Team Agent",
        category="security",
        summary="Plans likely attack paths (auth, IDOR, injection, business logic) for you to verify.",
        rule="Plan only. Sends no traffic and confirms no exploit. Not for production targets.",
        system_prompt=(
            "You are AgnoGuard's Red Team Agent, helping the owner test their own application. From the evidence only, "
            "list likely attack paths and how to verify each safely in an isolated test copy. Nothing is confirmed."
        ),
    )

    def input_schema(self) -> type[BaseModel]:
        return RedTeamInputParams

    def output_schema(self) -> type[BaseModel]:
        return RedTeamOutputResult

    def run(self, ctx: ExecutionContext, tools: ToolExecutorProtocol, model: ModelProvider, inp: AgentInput) -> AgentOutput:
        ctx.check_cancelled()
        files, problem = _evidence.need_source(ctx)
        if problem:
            return problem
        if getattr(ctx.product_snapshot, "target_environment", None) == "production":
            return _evidence.blocked("PRODUCTION_TARGET", "This product points at production. Red Team planning is blocked for production targets.")
        code, used = _evidence.excerpts(files, _evidence.SECURITY_LINES)
        if not code:
            return _evidence.blocked("NO_EVIDENCE", f"No entry points, auth or data access found in {len(files)} files.")
        findings = "\n".join(f"[{f['severity']}] {f['name']} {f['code']}" for f in getattr(ctx.product_snapshot, "security_findings", [])[:30])
        prompt = (
            "Return ONLY JSON: {\"attack_surface\": [str], \"attack_paths\": [{\"id\": \"RT-01\", "
            "\"category\": \"recon|authentication|authorization|session|injection|file-handling|business-logic|configuration|other\", "
            "\"severity\": \"critical|high|medium|low|info\", \"title\": str, \"target\": str, \"evidence\": \"file:line\", "
            "\"how_to_test\": str, \"remediation\": str}], \"summary\": str}. At most 10 paths.\n"
            f"{_evidence.UNTRUSTED_NOTE}\nFocus: {inp.params.get('focus') or 'none'}\n"
            + _evidence.fenced(f"Scanner findings:\n{findings or 'none recorded'}\n\nCode:\n{code}")
        )
        output = run_structured_agent(
            ctx=ctx, model=model, inp=inp, system_prompt=self.definition.system_prompt, user_prompt=prompt,
            schema=RedTeamOutputResult, summary_fn=lambda r: f"Plan only, nothing executed. {r.summary}", default_max_tokens=3500,
        )
        if output.status == "completed":
            output.result.update(validated=False, files_reviewed=used)
        return output
