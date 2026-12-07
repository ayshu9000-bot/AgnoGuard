"""AI Application Security Agent (AISEC01-AISEC12): reviews LLM, RAG, MCP and agent code."""

import re
from typing import Literal

from pydantic import BaseModel, Field

from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ModelProvider
from ..tools.base import ToolExecutorProtocol
from . import _evidence
from ._helpers import run_structured_agent

CONTROLS = {
    "AISEC01": "Prompt injection",
    "AISEC02": "Jailbreak resistance",
    "AISEC03": "Sensitive data leakage",
    "AISEC04": "RAG access control",
    "AISEC05": "RAG / knowledge poisoning",
    "AISEC06": "Agent tool permissions",
    "AISEC07": "MCP security",
    "AISEC08": "Memory poisoning",
    "AISEC09": "Privilege escalation through the agent",
    "AISEC10": "Excessive agency",
    "AISEC11": "Model output validation",
    "AISEC12": "Cost and resource abuse",
}
AI_LINES = re.compile(
    r"\b(openai|anthropic|google\.generativeai|google-genai|@google/genai|langchain|langgraph|llama[_-]?index|ollama|openrouter|litellm|"
    r"chromadb|pinecone|qdrant|weaviate|pgvector|fastmcp|modelcontextprotocol)\b|chat\.completions|messages\.create|generate_content|system_prompt",
    re.I,
)


class ControlResult(BaseModel):
    control_id: str = Field(max_length=16)
    status: Literal["finding", "no_issue_seen", "not_assessable"]
    severity: Literal["critical", "high", "medium", "low", "info"] = "info"
    evidence: str = Field(default="", max_length=300)
    description: str = Field(max_length=600)
    recommendation: str = Field(default="", max_length=600)
    title: str = Field(default="", max_length=160)


class AISecurityInputParams(BaseModel):
    focus: str = Field(default="", max_length=300)


class AISecurityOutputResult(BaseModel):
    applicable: bool = True
    controls: list[ControlResult] = Field(default_factory=list, max_length=24)
    summary: str = Field(min_length=1, max_length=1000)
    files_reviewed: list[str] = Field(default_factory=list)
    not_reported: list[str] = Field(default_factory=list)


class AISecurityAgent(AgentBase):
    definition = AgentDefinition(
        id="ai-security",
        name="AI Application Security Agent",
        category="security",
        summary="Reviews LLM, RAG, MCP and agent code against AISEC01-AISEC12.",
        rule="Read-only code review. Advisory. Never sends attack prompts to the app.",
        system_prompt=(
            "You are AgnoGuard's AI Application Security Agent. Review the code only against the listed controls. "
            "A finding must cite file:line. If the code shown cannot answer a control, say not_assessable."
        ),
    )

    def input_schema(self) -> type[BaseModel]:
        return AISecurityInputParams

    def output_schema(self) -> type[BaseModel]:
        return AISecurityOutputResult

    def run(self, ctx: ExecutionContext, tools: ToolExecutorProtocol, model: ModelProvider, inp: AgentInput) -> AgentOutput:
        ctx.check_cancelled()
        files, problem = _evidence.need_source(ctx)
        if problem:
            return problem
        code, used = _evidence.excerpts(files, AI_LINES)
        if not code:  # a fixed-code answer: no AI libraries or model calls to review
            message = f"No LLM, RAG or MCP code found in {len(files)} files scanned. AISEC controls were not assessed."
            result = AISecurityOutputResult(applicable=False, summary=message)
            return AgentOutput(status="completed", result=result.model_dump(), summary=message)
        listed = "\n".join(f"{k}: {v}" for k, v in CONTROLS.items())
        prompt = (
            "Return ONLY JSON: {\"applicable\": true, \"controls\": [{\"control_id\": \"AISEC01\", \"status\": \"finding|no_issue_seen|not_assessable\", "
            "\"severity\": \"critical|high|medium|low|info\", \"title\": str, \"evidence\": \"file:line\", \"description\": str, \"recommendation\": str}], "
            f"\"summary\": str}}.\nControls:\n{listed}\n{_evidence.UNTRUSTED_NOTE}\nFocus: {inp.params.get('focus') or 'none'}\n"
            + _evidence.fenced(code)
        )
        output = run_structured_agent(
            ctx=ctx, model=model, inp=inp, system_prompt=self.definition.system_prompt, user_prompt=prompt,
            schema=AISecurityOutputResult, summary_fn=lambda r: r.summary, default_max_tokens=3500,
        )
        if output.status == "completed":
            controls = [c for c in output.result["controls"] if c["control_id"] in CONTROLS]
            answered = {c["control_id"] for c in controls}
            output.result.update(applicable=True, controls=controls, files_reviewed=used, not_reported=[k for k in CONTROLS if k not in answered])
        return output
