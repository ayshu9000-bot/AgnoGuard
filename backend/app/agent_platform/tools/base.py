"""Tool Definitions, Schemas and Protocols."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from pydantic import BaseModel

if TYPE_CHECKING:
    from ..context import ExecutionContext


@dataclass
class ToolResult:
    """Standardized output of a tool execution."""

    status: str  # "success" | "error" | "blocked" | "cancelled"
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    duration_ms: int = 0


@dataclass(frozen=True)
class ToolDefinition:
    """Specification of an executable tool."""

    name: str
    description: str
    parameters_schema: type[BaseModel]
    destructive: bool = False
    needs_approval: bool = False
    timeout_s: float = 30.0

    def to_function_dict(self) -> dict[str, Any]:
        """Convert to OpenAI / Anthropic function declaration format."""
        schema = self.parameters_schema.model_json_schema()
        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": schema.get("properties", {}),
                "required": schema.get("required", []),
            },
        }


class ToolProtocol(Protocol):
    definition: ToolDefinition

    def execute(self, ctx: "ExecutionContext", arguments: dict[str, Any]) -> ToolResult:
        """Execute the tool action within the execution context boundary."""
        ...


class ToolExecutorProtocol(Protocol):
    def execute(self, ctx: "ExecutionContext", tool_name: str, arguments: dict[str, Any]) -> ToolResult:
        ...
