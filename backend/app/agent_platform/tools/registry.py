"""Tool Registry for System and Domain Tools."""

from typing import Any

from .base import ToolDefinition, ToolProtocol


class ToolRegistry:
    """Catalog of registered, executable tools available to agents."""

    _tools: dict[str, ToolProtocol] = {}

    @classmethod
    def register(cls, tool: ToolProtocol) -> None:
        cls._tools[tool.definition.name] = tool

    @classmethod
    def get(cls, name: str) -> ToolProtocol | None:
        return cls._tools.get(name)

    @classmethod
    def list_definitions(cls) -> list[ToolDefinition]:
        return [t.definition for t in cls._tools.values()]

    @classmethod
    def get_function_declarations(cls, tool_names: list[str] | None = None) -> list[dict[str, Any]]:
        declarations = []
        for name, tool in cls._tools.items():
            if tool_names is None or name in tool_names:
                declarations.append(tool.definition.to_function_dict())
        return declarations
