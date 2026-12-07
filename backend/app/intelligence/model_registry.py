"""Model Registry and Provider Factory for AgnoGuard Intelligence.

Supports self-hostable open-weight models (Ollama, vLLM) and hosted APIs (Anthropic, OpenRouter).
"""

import os
from typing import Any

from app import ai_settings
from app.config import settings
from .model_provider import (
    AnthropicProvider,
    MockModelProvider,
    ModelProvider,
    OllamaProvider,
    OpenRouterProvider,
    VLLMProvider,
)

OPEN_WEIGHT_MODELS = {
    "qwen2.5-coder": {
        "label": "Qwen 2.5 Coder (7B / 32B)",
        "license": "Apache-2.0",
        "recommended_for": ["code_analysis", "qa_planning", "remediation"],
        "self_hostable": True,
    },
    "deepseek-r1": {
        "label": "DeepSeek R1 (Distill 7B / 14B)",
        "license": "MIT",
        "recommended_for": ["reasoning", "vulnerability_correlation", "root_cause"],
        "self_hostable": True,
    },
    "llama-3.3": {
        "label": "Llama 3.3 (70B Instruct)",
        "license": "Llama 3.3 Community",
        "recommended_for": ["architecture_analysis", "devops_planning"],
        "self_hostable": True,
    },
}

SUPPORTED_PROVIDERS = ["ollama", "vllm", "openrouter", "google", "openai", "anthropic", "mock"]


def get_model_provider(
    provider_override: str | None = None,
    model_override: str | None = None,
    canned_replies: dict[str, str] | None = None,
) -> ModelProvider:
    """Factory resolving the active ModelProvider based on environment, settings, or test overrides."""
    provider = (provider_override or os.environ.get("AGNOGUARD_INTELLIGENCE_PROVIDER") or settings.ai_provider or "mock").strip().lower()
    
    # If explicitly mock or in isolated tests without API keys
    if provider == "mock":
        return MockModelProvider(canned_replies=canned_replies)

    if provider == "ollama" and settings.ai_api_key and settings.ai_api_key.get_secret_value().strip():
        return OpenRouterProvider(
            api_key=settings.ai_api_key.get_secret_value().strip(),
            model=model_override or ai_settings.get_model(),
            url=ai_settings.chat_url("ollama"),  # https only
            label="ollama",
        )

    if provider == "ollama":  # no key: a server on this PC
        base_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
        model = model_override or os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")
        return OllamaProvider(base_url=base_url, model=model)

    if provider == "vllm":
        base_url = os.environ.get("VLLM_BASE_URL", "http://localhost:8000/v1")
        model = model_override or os.environ.get("VLLM_MODEL", "Qwen/Qwen2.5-Coder-7B-Instruct")
        return VLLMProvider(base_url=base_url, model=model)

    key = settings.ai_api_key.get_secret_value().strip() if settings.ai_api_key else ""
    if not key:
        # Never pretend: without a key every call fails with the reason, and the run shows it.
        # Canned replies only when the mock provider is asked for by name (tests, evaluation).
        return NotConfiguredProvider(provider)

    if provider == "anthropic":
        model = model_override or settings.ai_model or "claude-sonnet-4-5"
        return AnthropicProvider(api_key=key, model=model)

    model = model_override or ai_settings.get_model()
    return OpenRouterProvider(
        api_key=key,
        model=model,
        url=ai_settings.chat_url(provider),
        label=provider,
    )


class NotConfiguredProvider(ModelProvider):
    """Stands in when no model can be reached: every call fails with the reason instead of a made-up reply."""

    def __init__(self, provider: str, reason: str | None = None):
        self.provider = provider
        self.reason = reason or f"No AI key is set for {provider}. Add AGNOGUARD_AI_API_KEY to backend/.env and restart the backend."

    def complete(self, prompt: str, system: str | None = None, max_tokens: int = 1500, temperature: float = 0.0, timeout_s: float = 60.0):
        raise RuntimeError(self.reason)
