"""Base protocol and types for AI Model Providers."""

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ChatMessage:
    role: str  # "system" | "user" | "assistant" | "tool"
    content: str
    tool_call_id: str | None = None
    name: str | None = None


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ModelResponse:
    content: str
    model: str
    provider: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_cost_usd: float = 0.0
    tool_calls: list[ToolCallRequest] = field(default_factory=list)


class ModelProvider(Protocol):
    """Protocol for unified AI model interaction."""

    provider_name: str

    def generate(
        self,
        model: str,
        messages: list[ChatMessage],
        temperature: float = 0.0,
        max_tokens: int = 2048,
        timeout_s: float = 60.0,
        tools: list[dict[str, Any]] | None = None,
    ) -> ModelResponse:
        """Synchronous chat completion with optional native tool calling."""
        ...
