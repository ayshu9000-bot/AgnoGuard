"""Model Provider Normalized Exceptions."""

class ModelProviderError(Exception):
    """Base exception for all model provider failures."""

class AuthenticationError(ModelProviderError):
    """Refused API key or missing credentials."""

class RateLimitError(ModelProviderError):
    """Provider rate limit reached (HTTP 429)."""

class InsufficientCreditError(ModelProviderError):
    """Account out of credits or quota exceeded."""

class ContextLengthExceededError(ModelProviderError):
    """Prompt length exceeded model token capacity."""

class ModelNotFoundError(ModelProviderError):
    """Requested model identifier is invalid or unavailable."""

class ProviderConnectionError(ModelProviderError):
    """Network connection failure or gateway timeout."""

class InvalidResponseError(ModelProviderError):
    """Model output could not be parsed or failed structured validation."""
