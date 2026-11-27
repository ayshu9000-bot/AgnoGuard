"""Unit tests for Agent Platform Core: Schemas, Tools, Redaction, and Providers."""

import pytest
from app.agent_platform.context import ExecutionContext, SecretRedactor, SecurityViolationError
from app.agent_platform.models.base import ChatMessage, ModelResponse
from app.agent_platform.models.exceptions import AuthenticationError, RateLimitError
from app.agent_platform.models.openrouter_provider import OpenRouterProvider
from app.agent_platform.tools.base import ToolDefinition, ToolProtocol, ToolResult
from app.agent_platform.tools.builtins.filesystem_tool import FilesystemTool
from app.agent_platform.tools.executor import ToolExecutor
from app.agent_platform.tools.registry import ToolRegistry
from pydantic import BaseModel, Field


class DummyParams(BaseModel):
    command: str = Field(..., description="Action to run")


class DummyTool(ToolProtocol):
    definition = ToolDefinition(
        name="dummy_tool",
        description="A dummy test tool",
        parameters_schema=DummyParams,
        destructive=False,
        needs_approval=False,
    )

    def execute(self, ctx: ExecutionContext, arguments: dict) -> ToolResult:
        return ToolResult(status="success", data={"result": f"Executed: {arguments['command']}"})


class DestructiveTool(ToolProtocol):
    definition = ToolDefinition(
        name="destructive_tool",
        description="A tool that requires approval",
        parameters_schema=DummyParams,
        destructive=True,
        needs_approval=True,
    )

    def execute(self, ctx: ExecutionContext, arguments: dict) -> ToolResult:
        return ToolResult(status="success", data={"deleted": True})


def test_secret_redactor_scrubs_tokens():
    redactor = SecretRedactor(known_secrets=["super_secret_value_123"])
    text = "Key sk-ant-1234567890abcdef and secret super_secret_value_123"
    scrubbed = redactor.scrub(text)
    assert "sk-ant-[REDACTED]" in scrubbed
    assert "[REDACTED_SECRET]" in scrubbed
    assert "super_secret_value_123" not in scrubbed


def test_tool_executor_blocks_unregistered_tool():
    executor = ToolExecutor(record_calls=False)
    ctx = ExecutionContext(run_id="test", product_id=None, assessment_id=None, owner_id="user")
    res = executor.execute(ctx, "unregistered_tool_xyz", {})
    assert res.status == "error"
    assert "is not registered" in res.error


def test_tool_executor_runs_registered_tool():
    ToolRegistry.register(DummyTool())
    executor = ToolExecutor(record_calls=False)
    ctx = ExecutionContext(run_id="test", product_id=None, assessment_id=None, owner_id="user")
    res = executor.execute(ctx, "dummy_tool", {"command": "hello world"})
    assert res.status == "success"
    assert res.data["result"] == "Executed: hello world"


def test_destructive_tool_requires_approval():
    ToolRegistry.register(DestructiveTool())
    executor = ToolExecutor(record_calls=False)
    ctx = ExecutionContext(run_id="test", product_id=None, assessment_id=None, owner_id="user")

    # Without approval -> blocked
    res = executor.execute(ctx, "destructive_tool", {"command": "rm -rf"})
    assert res.status == "blocked"
    assert "requires explicit approval" in res.error

    # An agent cannot approve itself through its own arguments
    res_self = executor.execute(ctx, "destructive_tool", {"command": "rm -rf", "approved": True})
    assert res_self.status == "blocked"

    # Approval granted by the backend (context) -> success
    ctx_ok = ExecutionContext(run_id="test", product_id=None, assessment_id=None, owner_id="user", approved_tools=frozenset({"destructive_tool"}))
    res_approved = executor.execute(ctx_ok, "destructive_tool", {"command": "rm -rf"})
    assert res_approved.status == "success"
    assert res_approved.data["deleted"] is True


def test_allowlist_enforced_by_executor():
    ToolRegistry.register(DummyTool())
    executor = ToolExecutor(record_calls=False)
    ctx = ExecutionContext(run_id="test", product_id=None, assessment_id=None, owner_id="user", allowed_tools=frozenset({"other"}))
    res = executor.execute(ctx, "dummy_tool", {"command": "x"})
    assert res.status == "blocked"


def test_nested_secrets_are_scrubbed_in_audit_records():
    from app.agent_platform.tools.executor import _scrub

    ctx = ExecutionContext(run_id="t", product_id=None, assessment_id=None, owner_id="u", redactor=SecretRedactor(known_secrets=["hunter2hunter2"]))
    out = _scrub({"a": {"b": ["x hunter2hunter2", {"c": "hunter2hunter2"}]}}, ctx)
    assert "hunter2hunter2" not in str(out)


def test_filesystem_tool_traversal_jail(tmp_path):
    root = tmp_path / "product_root"
    root.mkdir()
    secret_file = tmp_path / "secret.env"
    secret_file.write_text("TOP_SECRET=true")

    tool = FilesystemTool()
    ctx = ExecutionContext(run_id="test", product_id="prd_1", assessment_id=None, owner_id="user", product_root=root)

    # Attempt path traversal
    with pytest.raises(SecurityViolationError):
        tool.execute(ctx, {"action": "read_file", "path": "../secret.env"})


def test_openrouter_provider_requires_api_key():
    provider = OpenRouterProvider(api_key="")
    with pytest.raises(AuthenticationError):
        provider.generate(model="test", messages=[ChatMessage(role="user", content="hi")])
