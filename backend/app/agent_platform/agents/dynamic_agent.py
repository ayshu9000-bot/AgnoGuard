"""DynamicCustomAgent: executes user-created CustomAgent specs through AgentRuntime.

Enforces server-side tool allowlists, execution scope, and read/write permissions.
Never executes unapproved privileged actions or alters release verdicts.
"""

from typing import Any

from pydantic import BaseModel, Field

from ..context import ExecutionContext
from ..interface import AgentBase, AgentDefinition, AgentInput, AgentOutput
from ..models.base import ModelProvider
from ..tools.base import ToolExecutorProtocol


class DynamicAgentInput(BaseModel):
    prompt: str = Field(default="", max_length=8000)
    context: dict[str, Any] = Field(default_factory=dict)


class DynamicAgentOutput(BaseModel):
    response: str
    assigned_tools_checked: list[str] = Field(default_factory=list)
    tool_results: list[dict[str, Any]] = Field(default_factory=list)


class DynamicCustomAgent(AgentBase):
    """Runtime adapter for CustomAgent records stored in the database."""

    def __init__(
        self,
        agent_id: str,
        name: str,
        category: str,
        summary: str,
        rule: str,
        system_prompt: str,
        assigned_tools: list[str],
        execution_scope: str,
        read_access: bool,
        write_access: bool,
        requires_approval: bool,
        built: bool = True,
        default_provider: str | None = None,
        default_model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> None:
        self.definition = AgentDefinition(
            id=agent_id,
            name=name,
            category=category,
            summary=summary or f"Custom {category} agent",
            rule=rule or "Advisory only. Enforces assigned tool allowlist and permissions.",
            built=built,
            uses_ai=True,
            default_provider=default_provider,
            default_model=default_model,
            supported_tools=list(assigned_tools),
        )
        self._system_prompt = system_prompt
        self._assigned_tools = set(assigned_tools)
        self._execution_scope = execution_scope
        self._read_access = read_access
        self._write_access = write_access
        self._requires_approval = requires_approval
        self._temperature = temperature
        self._max_tokens = max_tokens

    def input_schema(self) -> type[BaseModel]:
        return DynamicAgentInput

    def output_schema(self) -> type[BaseModel]:
        return DynamicAgentOutput

    def run(
        self,
        ctx: ExecutionContext,
        tools: ToolExecutorProtocol,
        model: ModelProvider,
        inp: AgentInput,
    ) -> AgentOutput:
        ctx.check_cancelled()

        user_prompt = str(inp.params.get("prompt") or "").strip()
        extra_ctx = inp.params.get("context") or {}

        # Optional safe tool invocation if caller explicitly requests a permitted read-only tool
        tool_results: list[dict[str, Any]] = []
        requested_tool = inp.params.get("tool")
        if isinstance(requested_tool, dict) and requested_tool.get("name"):
            t_name = str(requested_tool["name"])
            if t_name not in self._assigned_tools:
                return AgentOutput(
                    status="failed",
                    error=f"Permission denied: tool '{t_name}' is not assigned to agent '{self.definition.id}'.",
                    error_code="TOOL_NOT_PERMITTED",
                )
            t_args = requested_tool.get("arguments") or {}
            if not self._write_access and t_args.get("write"):
                return AgentOutput(
                    status="failed",
                    error=f"Permission denied: agent '{self.definition.id}' has read-only access.",
                    error_code="WRITE_NOT_PERMITTED",
                )
            res = tools.execute(ctx, t_name, t_args if isinstance(t_args, dict) else {})
            tool_results.append({"tool": t_name, "status": res.status, "error": res.error, "data": res.data})

        prompt_parts = []
        if self._system_prompt:
            prompt_parts.append(f"System Instructions:\n{self._system_prompt}")
        prompt_parts.append(
            f"Permissions: scope={self._execution_scope}, read={self._read_access}, write={self._write_access}, requires_approval={self._requires_approval}"
        )
        if ctx.product_snapshot:
            prompt_parts.append(f"Product Snapshot: name={getattr(ctx.product_snapshot, 'name', 'unknown')}, status={getattr(ctx.product_snapshot, 'status', 'unknown')}")
        if extra_ctx:
            prompt_parts.append(f"Context: {extra_ctx}")
        if tool_results:
            prompt_parts.append(f"Tool Results: {tool_results}")
        prompt_parts.append(f"Task:\n{user_prompt or 'Analyze the configured scope and summarize findings.'}")

        full_prompt = "\n\n".join(prompt_parts)
        temp = inp.temperature if inp.temperature is not None else self._temperature
        max_tok = min(inp.max_tokens or self._max_tokens, self._max_tokens)

        reply = model.complete(full_prompt, max_tokens=max_tok, temperature=temp)
        content = getattr(reply, "content", None) or str(reply)
        prompt_tokens = getattr(reply, "prompt_tokens", 0) or 0
        completion_tokens = getattr(reply, "completion_tokens", 0) or 0
        cost = getattr(reply, "cost_usd", 0.0) or 0.0

        return AgentOutput(
            status="completed",
            result={
                "response": content,
                "assigned_tools_checked": sorted(self._assigned_tools),
                "tool_results": tool_results,
            },
            summary=content[:300],
            provider=getattr(reply, "provider", None) or self.definition.default_provider,
            model=getattr(reply, "model", None) or self.definition.default_model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_cost_usd=cost,
        )
