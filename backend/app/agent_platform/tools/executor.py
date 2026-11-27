"""Tool Execution Engine with Permission Gating, Secret Redaction, and Audit Records."""

import time
from typing import Any

from app.db import SessionLocal
from app.models import AgentToolCall
from ..context import ExecutionContext, SecurityViolationError
from .base import ToolExecutorProtocol, ToolResult
from .registry import ToolRegistry


def _scrub(value: Any, ctx: ExecutionContext) -> Any:
    """Redact secrets in strings at any depth (dicts and lists included)."""
    if isinstance(value, str):
        return ctx.redactor.scrub(value)
    if isinstance(value, dict):
        return {k: _scrub(v, ctx) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(v, ctx) for v in value]
    return value


class ToolExecutor(ToolExecutorProtocol):
    """Executes tools safely within the runtime context."""

    def __init__(self, record_calls: bool = True):
        self.record_calls = record_calls

    def execute(self, ctx: ExecutionContext, tool_name: str, arguments: dict[str, Any]) -> ToolResult:
        ctx.check_cancelled()

        tool = ToolRegistry.get(tool_name)
        start_time = time.monotonic()

        if tool is None:
            res = ToolResult(status="error", error=f"Tool '{tool_name}' is not registered.")
            self._record(ctx, tool_name, arguments, res, 0)
            return res

        # Backend allowlist: independent of whatever the calling agent checked.
        if ctx.allowed_tools is not None and tool_name not in ctx.allowed_tools:
            res = ToolResult(status="blocked", error=f"Tool '{tool_name}' is not permitted for this run.")
            self._record(ctx, tool_name, arguments, res, 0)
            return res

        # Destructive tools need an approval granted by the backend (ctx). An "approved" value
        # inside the agent's own arguments is ignored: an agent cannot approve itself.
        if tool.definition.needs_approval or tool.definition.destructive:
            if tool_name not in ctx.approved_tools:
                res = ToolResult(
                    status="blocked",
                    error=f"Tool '{tool_name}' performs destructive actions and requires explicit approval.",
                )
                self._record(ctx, tool_name, arguments, res, 0)
                return res

        try:
            # Validate input arguments against tool's Pydantic schema
            validated_args = tool.definition.parameters_schema(**arguments).model_dump()
            res = tool.execute(ctx, validated_args)
        except SecurityViolationError as e:
            res = ToolResult(status="blocked", error=str(e))
        except Exception as e:
            res = ToolResult(status="error", error=f"Tool execution exception: {e}")

        duration_ms = int((time.monotonic() - start_time) * 1000)
        res.duration_ms = duration_ms

        self._record(ctx, tool_name, arguments, res, duration_ms)
        return res

    def _record(self, ctx: ExecutionContext, tool_name: str, arguments: dict[str, Any], res: ToolResult, duration_ms: int) -> None:
        if not self.record_calls or not ctx.run_id:
            return

        try:
            # Scrub secrets from arguments and output before database persistence
            safe_arguments = _scrub(arguments, ctx)
            safe_output = _scrub(res.data, ctx)
            safe_error = ctx.redactor.scrub(res.error) if res.error else None

            with SessionLocal() as db:
                call_record = AgentToolCall(
                    run_id=ctx.run_id,
                    tool_name=tool_name,
                    arguments=safe_arguments,
                    output=safe_output,
                    status=res.status,
                    error=safe_error,
                    duration_ms=duration_ms,
                )
                db.add(call_record)
                db.commit()
        except Exception:
            # Audit logging failures must not crash the tool execution loop
            pass
