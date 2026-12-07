"""OpenRouter / OpenAI compatible Model Provider with tool calling and retry backoff."""

import json
import random
import time
from typing import Any

import httpx

from .base import ChatMessage, ModelResponse, ToolCallRequest
from .exceptions import (
    AuthenticationError,
    ContextLengthExceededError,
    InsufficientCreditError,
    InvalidResponseError,
    ModelNotFoundError,
    ModelProviderError,
    ProviderConnectionError,
    RateLimitError,
)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


class OpenRouterProvider:
    provider_name = "openrouter"
    # USD per million tokens (input, output): an estimate. Subscription providers report none.
    rates: tuple[float, float] = (2.0, 8.0)

    def __init__(self, api_key: str, base_url: str = OPENROUTER_URL):
        self.api_key = api_key
        self.base_url = base_url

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
            raise AuthenticationError("AI provider API key is not configured.")

        formatted_msgs = []
        for m in messages:
            msg_dict: dict[str, Any] = {"role": m.role, "content": m.content}
            if m.tool_call_id:
                msg_dict["tool_call_id"] = m.tool_call_id
            if m.name:
                msg_dict["name"] = m.name
            formatted_msgs.append(msg_dict)

        payload: dict[str, Any] = {
            "model": model,
            "messages": formatted_msgs,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        if tools:
            payload["tools"] = [{"type": "function", "function": t} for t in tools]

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-Title": "AgnoGuard",
        }

        # Exponential backoff with jitter on transient rate limits
        retries = 2
        resp = None
        for attempt in range(retries + 1):
            try:
                with httpx.Client(timeout=timeout_s) as client:
                    resp = client.post(self.base_url, headers=headers, json=payload)
            except httpx.TimeoutException as e:
                raise ProviderConnectionError(f"AI provider request timed out: {e}") from e
            except httpx.HTTPError as e:
                raise ProviderConnectionError(f"Could not connect to AI provider: {e}") from e

            if resp.status_code == 429 and attempt < retries:
                sleep_s = (1.5 ** attempt) + (random.uniform(0.1, 0.5))
                time.sleep(sleep_s)
                continue
            break

        assert resp is not None

        if resp.status_code == 401 or resp.status_code == 403:
            raise AuthenticationError("AI API key refused by provider.")
        if resp.status_code == 402:
            where = " Add credit or a plan at ollama.com/plans." if self.provider_name == "ollama" else ""
            raise InsufficientCreditError(f"No usage credit on the {self.provider_name} account.{where}")
        if resp.status_code == 404 or (resp.status_code == 400 and "model" in resp.text.lower()):
            raise ModelNotFoundError(f"Model '{model}' is unavailable on provider.")
        if resp.status_code == 400 and ("context" in resp.text.lower() or "length" in resp.text.lower()):
            raise ContextLengthExceededError("Context window limit exceeded.")
        if resp.status_code == 429:
            raise RateLimitError("AI provider rate limit reached.")
        if resp.status_code != 200:
            raise ModelProviderError(f"Provider returned status {resp.status_code}: {resp.text[:300]}")

        try:
            body = resp.json()
            choice = body["choices"][0]["message"]
            content = choice.get("content") or ""
            raw_tool_calls = choice.get("tool_calls", [])
            tool_calls = []
            for tc in raw_tool_calls:
                fn = tc.get("function", {})
                args_str = fn.get("arguments", "{}")
                try:
                    args = json.loads(args_str) if isinstance(args_str, str) else args_str
                except Exception:
                    args = {}
                tool_calls.append(ToolCallRequest(id=tc.get("id", ""), name=fn.get("name", ""), arguments=args))

            usage = body.get("usage", {})
            p_tokens = usage.get("prompt_tokens", 0)
            c_tokens = usage.get("completion_tokens", 0)
            cost = (p_tokens * self.rates[0] / 1_000_000) + (c_tokens * self.rates[1] / 1_000_000)

            return ModelResponse(
                content=content,
                model=model,
                provider=self.provider_name,
                prompt_tokens=p_tokens,
                completion_tokens=c_tokens,
                total_cost_usd=round(cost, 6),
                tool_calls=tool_calls,
            )
        except Exception as e:
            raise InvalidResponseError(f"Failed to parse provider response: {e}") from e


class OllamaCloudProvider(OpenRouterProvider):
    """Ollama Cloud over its OpenAI-compatible API: same request, retry and error handling.
    The address is checked to be https when the provider is built, before any key is sent."""

    provider_name = "ollama"
    rates = (0.0, 0.0)  # billed by subscription, not per token

    def __init__(self, api_key: str):
        from ... import ai_settings  # noqa: PLC0415

        super().__init__(api_key, base_url=ai_settings.chat_url("ollama"))
