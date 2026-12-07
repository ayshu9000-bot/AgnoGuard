"""Anthropic Model Provider implementation with native tool calling."""

from typing import Any

import anthropic

from .base import ChatMessage, ModelResponse, ToolCallRequest
from .exceptions import (
    AuthenticationError,
    ContextLengthExceededError,
    InvalidResponseError,
    ModelNotFoundError,
    ModelProviderError,
    ProviderConnectionError,
    RateLimitError,
)


class AnthropicProvider:
    provider_name = "anthropic"

    def __init__(self, api_key: str):
        self.api_key = api_key

    def generate(
        self,
        model: str,
        messages: list[ChatMessage],
        temperature: float = 0.0,
        max_tokens: int = 2048,
        timeout_s: float = 60.0,
        tools: list[dict[str, Any]] | None = None,
    ) -> ModelResponse:
        if not self.api_key:
            raise AuthenticationError("Anthropic API key is not configured.")

        client = anthropic.Anthropic(api_key=self.api_key, max_retries=1, timeout=timeout_s)

        # Extract system prompt if present
        system_prompt = ""
        anthropic_messages = []
        for m in messages:
            if m.role == "system":
                system_prompt += m.content + "\n"
            else:
                anthropic_messages.append({"role": m.role, "content": m.content})

        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": anthropic_messages,
        }
        if system_prompt.strip():
            kwargs["system"] = system_prompt.strip()

        if tools:
            # Format tools for Anthropic schema
            anthropic_tools = []
            for t in tools:
                anthropic_tools.append({
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "input_schema": t.get("parameters", {"type": "object", "properties": {}}),
                })
            kwargs["tools"] = anthropic_tools

        try:
            resp = client.messages.create(**kwargs)
        except anthropic.AuthenticationError as e:
            raise AuthenticationError(f"Anthropic authentication failed: {e}") from e
        except anthropic.RateLimitError as e:
            raise RateLimitError(f"Anthropic rate limit reached: {e}") from e
        except anthropic.NotFoundError as e:
            raise ModelNotFoundError(f"Anthropic model '{model}' not found: {e}") from e
        except anthropic.BadRequestError as e:
            if "context" in str(e).lower() or "tokens" in str(e).lower():
                raise ContextLengthExceededError(f"Context length exceeded: {e}") from e
            raise InvalidResponseError(f"Invalid request to Anthropic: {e}") from e
        except anthropic.APIConnectionError as e:
            raise ProviderConnectionError(f"Could not reach Anthropic: {e}") from e
        except anthropic.APIError as e:
            raise ModelProviderError(f"Anthropic API error: {e}") from e

        content_text = ""
        tool_calls = []
        for block in resp.content:
            if block.type == "text":
                content_text += block.text
            elif block.type == "tool_use":
                tool_calls.append(
                    ToolCallRequest(
                        id=block.id,
                        name=block.name,
                        arguments=block.input if isinstance(block.input, dict) else {},
                    )
                )

        p_tokens = getattr(resp.usage, "input_tokens", 0)
        c_tokens = getattr(resp.usage, "output_tokens", 0)
        # Approximate standard pricing (Claude 3.5 Sonnet: $3 / MIn, $15 / MOut)
        cost = (p_tokens * 3.0 / 1_000_000) + (c_tokens * 15.0 / 1_000_000)

        return ModelResponse(
            content=content_text,
            model=model,
            provider="anthropic",
            prompt_tokens=p_tokens,
            completion_tokens=c_tokens,
            total_cost_usd=round(cost, 6),
            tool_calls=tool_calls,
        )
