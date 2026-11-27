"""Orchestrator Agent: advisory only, never executes. Reads assessment state and recommends
which specialists to invoke. Output is validated and consumed by deterministic nodes."""

from typing import Literal

from pydantic import BaseModel, Field

from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ModelProvider
from ..tools.base import ToolExecutorProtocol


class Recommendation(BaseModel):
    specialist: Literal["qa-lead", "security-lead", "devops-lead", "testing-agent", "failure-explainer", "ui-journeys", "api-actions"]
    reason: str = Field(min_length=1, max_length=500)
    priority: Literal["high", "medium", "low"] = "medium"


class OrchestratorInputParams(BaseModel):
    assessment_summary: str = Field(min_length=1, max_length=2000)
    check_states: dict[str, dict[str, str]] = Field(default_factory=dict)
    available_specialists: list[str] = Field(default_factory=list)


class OrchestratorOutputResult(BaseModel):
    recommendations: list[Recommendation] = Field(default_factory=list, max_length=10)
    overall_assessment: str = Field(min_length=1, max_length=1000)


class OrchestratorAgent(AgentBase):
    definition = AgentDefinition(
        id="orchestrator-agent",
        name="Orchestrator Agent",
        category="planning",
        summary="Advisory routing for multi-agent assessments.",
        rule="Advisory only. Never executes. Recommends specialists.",
        built=True,
        uses_ai=True,
        system_prompt=(
            "You are the Master Orchestrator Agent for AgnoGuard.\n"
            "Analyze natural-language engineering requirements, ApplicationProfile discovery facts, and architectural context.\n"
            "Decompose high-level engineering objectives into structured DAG subtasks, assign registered agents with approved tool whitelists, "
            "and enforce safety gates: never execute arbitrary shell commands directly; gate destructive pentesting behind human approval."
        ),
    )

    def input_schema(self) -> type[BaseModel]:
        return OrchestratorInputParams

    def output_schema(self) -> type[BaseModel]:
        return OrchestratorOutputResult

    def run(
        self,
        ctx: ExecutionContext,
        tools: ToolExecutorProtocol,
        model: ModelProvider,
        inp: AgentInput,
    ) -> AgentOutput:
        ctx.check_cancelled()
        # Snapshot-driven: the orchestrator reads whatever the snapshot provides.
        snapshot = ctx.product_snapshot or {}
        assessment = snapshot.get("assessment", {})
        checks = assessment.get("checks", [])
        summary = f"Assessment for product {snapshot.get('name', 'unknown')}: {len(checks)} check(s) configured."
        check_states = {c.get("key", ""): {"status": c.get("status", "unknown")} for c in checks if isinstance(c, dict)}
        specialists = ["qa-lead", "security-lead", "devops-lead", "testing-agent", "failure-explainer"]
        params = inp.params
        assessment_summary = params.get("assessment_summary", summary)
        check_states_param = params.get("check_states", check_states)
        available_specialists = params.get("available_specialists", specialists)

        prompt = (
            "You are the Orchestrator Agent for AgnoGuard. Read the assessment summary and recommend which specialists "
            "to invoke. Be concise. Do not claim to have run any tests. Output JSON matching the schema.\n\n"
            f"Assessment summary: {assessment_summary}\n"
            f"Check states: {check_states_param}\n"
            f"Available specialists: {available_specialists}\n"
        )
        raw = model.complete(prompt, max_tokens=1000, temperature=0.3)
        # Phase 4 skeleton: return a placeholder until the full parsing/validation is wired.
        return AgentOutput(
            status="completed",
            result={"recommendations": [], "overall_assessment": "Orchestrator agent run completed (Phase 4 skeleton)."},
            summary="Orchestrator advisory complete.",
            provider="placeholder",
            model="placeholder",
        )
