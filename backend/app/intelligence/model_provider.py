"""Provider-independent model abstractions and execution metadata for AgnoGuard Intelligence."""

import abc
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, TypeVar
from pydantic import BaseModel

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


@dataclass
class LLMExecutionMetadata:
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0
    is_mock: bool = False
    timestamp: str = ""


class ModelProvider(abc.ABC):
    """Abstract interface for all LLM providers (Anthropic, OpenRouter, Ollama, vLLM, Mock)."""

    @abc.abstractmethod
    def complete(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 1500,
        temperature: float = 0.0,
        timeout_s: float = 60.0,
    ) -> tuple[str, LLMExecutionMetadata]:
        """Executes completion, returning (raw_text_reply, execution_metadata)."""
        pass


class MockModelProvider(ModelProvider):
    """Deterministic model provider for offline testing, CI, and evaluation benchmarks."""

    def __init__(self, canned_replies: dict[str, str] | None = None, default_reply: str = "{}"):
        self.canned_replies = canned_replies or {}
        self.default_reply = default_reply

    def complete(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 1500,
        temperature: float = 0.0,
        timeout_s: float = 60.0,
    ) -> tuple[str, LLMExecutionMetadata]:
        t0 = time.monotonic()
        reply = self.default_reply
        for key, val in self.canned_replies.items():
            if key in prompt or (system and key in system):
                reply = val
                break
        latency = int((time.monotonic() - t0) * 1000)

        meta = LLMExecutionMetadata(
            provider="mock",
            model="mock-intelligence-v1",
            prompt_tokens=len(prompt) // 4,
            completion_tokens=len(reply) // 4,
            total_tokens=(len(prompt) + len(reply)) // 4,
            latency_ms=latency,
            is_mock=True,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )
        return reply, meta


class OllamaProvider(ModelProvider):
    """Local, self-hostable open-weight model serving via Ollama (e.g. Qwen2.5-Coder, DeepSeek-R1)."""

    def __init__(self, base_url: str | None = None, model: str | None = None):
        from ..config import settings

        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = model or settings.ai_model or "qwen2.5-coder:7b"

    def complete(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 1500,
        temperature: float = 0.0,
        timeout_s: float = 60.0,
    ) -> tuple[str, LLMExecutionMetadata]:
        import httpx
        t0 = time.monotonic()
        url = f"{self.base_url}/api/chat"
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }

        try:
            r = httpx.post(url, json=payload, timeout=timeout_s)
            r.raise_for_status()
            data = r.json()
            reply = data.get("message", {}).get("content", "")
            prompt_toks = data.get("prompt_eval_count", len(prompt) // 4)
            comp_toks = data.get("eval_count", len(reply) // 4)
        except Exception as exc:
            raise RuntimeError(f"Ollama completion failed: {exc}") from exc

        latency = int((time.monotonic() - t0) * 1000)
        meta = LLMExecutionMetadata(
            provider="ollama",
            model=self.model,
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
            total_tokens=prompt_toks + comp_toks,
            latency_ms=latency,
            is_mock=False,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )
        return reply, meta


class VLLMProvider(ModelProvider):
    """High-throughput local self-hosted open-weight serving via vLLM OpenAI-compatible endpoint."""

    def __init__(self, base_url: str | None = None, model: str | None = None):
        from ..config import settings

        self.base_url = (base_url or settings.vllm_base_url).rstrip("/")
        self.model = model or settings.ai_model or "Qwen/Qwen2.5-Coder-7B-Instruct"

    def complete(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 1500,
        temperature: float = 0.0,
        timeout_s: float = 60.0,
    ) -> tuple[str, LLMExecutionMetadata]:
        import httpx
        t0 = time.monotonic()
        url = f"{self.base_url}/chat/completions"
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        try:
            r = httpx.post(url, json=payload, timeout=timeout_s)
            r.raise_for_status()
            data = r.json()
            reply = data["choices"][0]["message"]["content"] or ""
            usage = data.get("usage", {})
            prompt_toks = usage.get("prompt_tokens", len(prompt) // 4)
            comp_toks = usage.get("completion_tokens", len(reply) // 4)
        except Exception as exc:
            raise RuntimeError(f"vLLM completion failed: {exc}") from exc

        latency = int((time.monotonic() - t0) * 1000)
        meta = LLMExecutionMetadata(
            provider="vllm",
            model=self.model,
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
            total_tokens=prompt_toks + comp_toks,
            latency_ms=latency,
            is_mock=False,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )
        return reply, meta


class OpenRouterProvider(ModelProvider):
    """Hosted multi-model provider gateway (OpenRouter)."""

    # Any OpenAI-compatible hosted provider: `label` names it in the execution record (e.g. "ollama").
    def __init__(self, api_key: str, model: str = "anthropic/claude-sonnet-4.5", url: str = "https://openrouter.ai/api/v1/chat/completions", label: str = "openrouter"):
        self.api_key = api_key
        self.model = model
        self.url = url
        self.label = label

    def complete(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 1500,
        temperature: float = 0.0,
        timeout_s: float = 60.0,
    ) -> tuple[str, LLMExecutionMetadata]:
        import httpx
        t0 = time.monotonic()
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if self.label == "openrouter":
            headers["X-Title"] = "AgnoGuard Intelligence"
        payload = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        try:
            r = httpx.post(self.url, headers=headers, json=payload, timeout=timeout_s)
            r.raise_for_status()
            data = r.json()
            reply = data["choices"][0]["message"]["content"] or ""
            usage = data.get("usage", {})
            prompt_toks = usage.get("prompt_tokens", len(prompt) // 4)
            comp_toks = usage.get("completion_tokens", len(reply) // 4)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            hint = " (no credits / plan limit)" if code == 402 else ""
            raise RuntimeError(f"{self.label} completion failed: HTTP {code}{hint}") from exc
        except Exception as exc:
            # The status and type only: an error text could echo the request.
            raise RuntimeError(f"{self.label} completion failed: {type(exc).__name__}") from exc

        latency = int((time.monotonic() - t0) * 1000)
        meta = LLMExecutionMetadata(
            provider=self.label,
            model=self.model,
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
            total_tokens=prompt_toks + comp_toks,
            latency_ms=latency,
            is_mock=False,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )
        return reply, meta


class AnthropicProvider(ModelProvider):
    """Direct Anthropic Claude integration."""

    def __init__(self, api_key: str, model: str = "claude-sonnet-4-5"):
        self.api_key = api_key
        self.model = model

    def complete(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 1500,
        temperature: float = 0.0,
        timeout_s: float = 60.0,
    ) -> tuple[str, LLMExecutionMetadata]:
        import anthropic
        t0 = time.monotonic()
        client = anthropic.Anthropic(api_key=self.api_key, max_retries=1, timeout=timeout_s)
        try:
            msg = client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system or "",
                messages=[{"role": "user", "content": prompt}],
                temperature=temperature,
            )
            reply = "".join(b.text for b in msg.content if b.type == "text")
            prompt_toks = getattr(msg.usage, "input_tokens", len(prompt) // 4)
            comp_toks = getattr(msg.usage, "output_tokens", len(reply) // 4)
        except Exception as exc:
            raise RuntimeError(f"Anthropic completion failed: {exc}") from exc

        latency = int((time.monotonic() - t0) * 1000)
        meta = LLMExecutionMetadata(
            provider="anthropic",
            model=self.model,
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
            total_tokens=prompt_toks + comp_toks,
            latency_ms=latency,
            is_mock=False,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )
        return reply, meta
