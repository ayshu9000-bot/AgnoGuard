"""Model Provider Factory."""

from app import ai_settings
from .anthropic_provider import AnthropicProvider
from .base import ModelProvider
from .openrouter_provider import OllamaCloudProvider, OpenRouterProvider


class ModelProviderFactory:
    """Instantiates and returns the configured model provider."""

    @staticmethod
    def get_provider(provider_name: str | None = None, api_key: str | None = None) -> ModelProvider:
        name = (provider_name or ai_settings.get_provider() or "openrouter").lower()
        key = api_key or ai_settings.get_api_key() or ""

        if name == "anthropic":
            return AnthropicProvider(api_key=key)
        if name == "ollama":
            return OllamaCloudProvider(api_key=key)
        return OpenRouterProvider(api_key=key, base_url=ai_settings.chat_url(name))
