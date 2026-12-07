"""Testing Agent: a plain-language request becomes a checked test plan.

The plan is built by app.planner — the same SYSTEM prompt, the same reply checks and the same
build_plan() the plan lifecycle uses — so an agent run and a drafted plan cannot drift apart.
What differs is the contract: a run fails (AI_OUTPUT_INVALID) when the model's reply is not a
valid plan, instead of guessing, and the output is the plan draft in the shape a TestPlan
stores. planner.sync_agent_run turns a completed run into a real plan the owner can approve.
"""

import json
from types import SimpleNamespace
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic.alias_generators import to_camel

from ... import ai_settings, planner
from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ChatMessage, ModelProvider
from ..tools.base import ToolExecutorProtocol


class TestingAgentInputParams(BaseModel):
    request: str = Field(..., description="Natural language test goal or requirements")
    max_items: int = Field(5, ge=1, le=20)


Capability = Literal["ui", "api", "performance", "security", "deployment"]  # the checks AgnoGuard really has


class _ReplyItem(BaseModel):
    """One item in the model's reply — the strict contract a run must satisfy. "settings" is what
    the shared prompt asks for; "options" is accepted so an older reply still validates."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    capability: Capability
    title: str = Field(min_length=1, max_length=200)
    why: str = Field(min_length=1, max_length=500)
    settings: dict[str, Any] = Field(default_factory=dict, validation_alias=AliasChoices("settings", "options"))


class _ReplyNotPlanned(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    what: str = Field(min_length=1, max_length=200)
    why: str = Field(min_length=1, max_length=500)


class _PlanReply(BaseModel):
    """What the model must answer. Anything else is not a plan and the run fails."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    summary: str = Field(min_length=1, max_length=1000)
    items: list[_ReplyItem] = Field(default_factory=list, max_length=20)
    not_planned: list[_ReplyNotPlanned] = Field(default_factory=list, validation_alias=AliasChoices("not_planned", "notPlanned"))  # noqa: N815

    @model_validator(mode="after")
    def not_empty(self) -> "_PlanReply":
        if not self.items and not self.not_planned:
            raise ValueError("A plan needs at least one item, or a reason for planning none")
        return self


class _PlanItemRecord(BaseModel):
    """One item of the finished plan — the same shape a TestPlan stores."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, alias_generator=to_camel)

    id: str
    capability: str
    title: str
    why: str
    options: dict[str, Any] = Field(default_factory=dict)
    needs_approval: bool = False
    status: str = "planned"
    detail: str | None = None
    run_id: str | None = None
    failed: int | None = None


class _NotPlannedRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    what: str
    why: str


class TestingAgentOutputResult(BaseModel):
    """The finished plan draft — the shape a TestPlan stores."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1)
    items: list[_PlanItemRecord] = Field(default_factory=list)
    not_planned: list[_NotPlannedRecord] = Field(default_factory=list)


def _problems(exc: ValidationError) -> list[dict[str, str]]:
    """What is wrong, by field. Never the model's own text (that goes in `raw_reply`)."""
    return [{"field": ".".join(str(p) for p in e["loc"]) or "(reply)", "message": e["msg"]} for e in exc.errors()][:10]


# A run without a product still plans: every check reports why it can't run.
_NO_PRODUCT = SimpleNamespace(
    status="ready", source_root=None, discovery={}, target_url=None,
    target_environment=None, target_authorized_at=None, sandbox=None,
)


class TestingAgent(AgentBase):
    definition = AgentDefinition(
        id="testing-agent",
        name="Testing Agent",
        category="planning",
        summary="Plain request to a checked test plan.",
        rule="Proposes only. You approve. Limits enforced.",
        built=True,
        uses_ai=True,
        supported_tools=["filesystem_tool"],
        system_prompt=planner.SYSTEM,
    )

    def input_schema(self) -> type[BaseModel]:
        return TestingAgentInputParams

    def output_schema(self) -> type[BaseModel]:
        return TestingAgentOutputResult

    def run(
        self,
        ctx: ExecutionContext,
        tools: ToolExecutorProtocol,
        model: ModelProvider,
        inp: AgentInput,
    ) -> AgentOutput:
        ctx.check_cancelled()

        req_text = str(inp.params.get("request") or "")
        product = ctx.product_snapshot or _NO_PRODUCT

        # A peek at the product's files is kept as a tool call for the audit trail. Its names are
        # not sent to the model: planner.build_input shares only structural facts, as designed.
        tools.execute(ctx, "filesystem_tool", {"action": "list_dir", "path": ""})

        user_prompt = planner.build_input(product, ctx.redactor.scrub(req_text) or "")

        ctx.check_cancelled()

        resp = model.generate(
            model=inp.model or ai_settings.get_model(),
            messages=[
                ChatMessage(role="system", content=planner.SYSTEM),
                ChatMessage(role="user", content=ctx.redactor.scrub(user_prompt) or ""),
            ],
            temperature=0.0 if inp.temperature is None else inp.temperature,
            max_tokens=inp.max_tokens,
            timeout_s=inp.timeout_s,
        )

        ctx.check_cancelled()

        # The model's reply must be exactly a plan. If it is not, the run FAILS with that reason:
        # nothing is guessed, filled in or replaced, and nothing invalid is passed on.
        raw_text = resp.content.strip()
        if raw_text.startswith("```"):  # a markdown fence around the JSON is formatting, not content
            lines = raw_text.splitlines()
            lines = lines[1:] if lines and lines[0].startswith("```") else lines
            lines = lines[:-1] if lines and lines[-1].startswith("```") else lines
            raw_text = "\n".join(lines).strip()

        def invalid(problems: list[dict[str, str]]) -> AgentOutput:
            return AgentOutput(
                status="failed",
                error_code="AI_OUTPUT_INVALID",
                error=f"The model's reply is not a valid test plan: {problems[0]['field']}: {problems[0]['message']}",
                result={"validation_errors": problems, "raw_reply": raw_text[:4000]},
                summary="The model did not return a valid plan.",
                provider=resp.provider,
                model=resp.model,
                prompt_tokens=resp.prompt_tokens,
                completion_tokens=resp.completion_tokens,
                total_cost_usd=resp.total_cost_usd,
            )

        try:
            parsed = json.loads(raw_text)
        except ValueError as e:
            return invalid([{"field": "(reply)", "message": f"Not valid JSON: {e}"}])
        if not isinstance(parsed, dict):
            return invalid([{"field": "(reply)", "message": "Expected a JSON object"}])
        try:
            reply = _PlanReply.model_validate(parsed)
        except ValidationError as e:
            return invalid(_problems(e))
        limit = int(inp.params.get("max_items", 5))
        if len(reply.items) > limit:
            return invalid([{"field": "items", "message": f"More than the {limit} items asked for ({len(reply.items)})"}])

        # The checked build: allow-listed settings validated by the same option models and limits
        # as a manual run or a drafted plan — the one build_plan() both paths share.
        try:
            summary, items, not_planned = planner.plan_from_items(
                reply.summary,
                [i.model_dump() for i in reply.items],
                [n.model_dump() for n in reply.not_planned],
                product,
            )
        except (ValueError, ValidationError) as e:
            return invalid([{"field": "(plan)", "message": f"The reply did not build a plan: {e}"}])

        return AgentOutput(
            status="completed",
            result={"summary": summary, "items": items, "not_planned": not_planned},
            summary=summary,
            provider=resp.provider,
            model=resp.model,
            prompt_tokens=resp.prompt_tokens,
            completion_tokens=resp.completion_tokens,
            total_cost_usd=resp.total_cost_usd,
        )
