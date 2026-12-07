"""AI model settings, read from backend/.env (AGNOGUARD_AI_PROVIDER / _AI_MODEL / _AI_API_KEY).

The key never leaves the backend: the API only returns a short hint (last 4 characters).
Change it by editing backend/.env and restarting the backend.
"""

from urllib.parse import urlparse

import anthropic
import httpx

from .config import settings
from .security import mask_secret

PROVIDERS = [
    {"id": "openrouter", "label": "OpenRouter"},
    {"id": "google", "label": "Google Gemini"},
    {"id": "openai", "label": "OpenAI"},
    {"id": "anthropic", "label": "Anthropic"},
    {"id": "ollama", "label": "Ollama Cloud"},
]
DEFAULT_MODELS = {
    "openrouter": "anthropic/claude-sonnet-4.5",
    "google": "gemini-3.1-flash-lite",
    "openai": "gpt-4o",
    "anthropic": "claude-opus-5-5",
    "ollama": "gpt-oss:120b",
}
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
GOOGLE_OPENAI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"
ANTHROPIC_OPENAI_URL = "https://api.anthropic.com/v1/chat/completions"  # Anthropic's OpenAI-compatible endpoint
PROVIDER_URLS = {
    "openrouter": OPENROUTER_URL,
    "google": GOOGLE_OPENAI_URL,
    "openai": OPENAI_URL,
}
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def ollama_base() -> str:
    """Where Ollama requests go. The key is sent there, so it must be https; plain http is
    allowed only for a server on this PC (which needs no key)."""
    base = settings.ollama_base_url.strip().rstrip("/")
    u = urlparse(base)
    local = (u.hostname or "") in _LOCAL_HOSTS
    if not u.hostname or u.scheme not in ("https", "http") or (u.scheme == "http" and not local) or u.username or u.password:
        raise RuntimeError("AGNOGUARD_OLLAMA_BASE_URL must be an https:// address (http:// only for this PC).")
    return base


class UnsupportedProvider(RuntimeError):
    """The configured provider is not one AgnoGuard knows. The key is never sent to a guessed address."""


def _https_only(url: str) -> str:
    """The key is sent to this address, so it must be https (http only for a server on this PC)."""
    u = urlparse(url)
    local = (u.hostname or "") in _LOCAL_HOSTS
    if not u.hostname or u.scheme not in ("https", "http") or (u.scheme == "http" and not local) or u.username or u.password:
        raise RuntimeError("AGNOGUARD_AI_BASE_URL must be an https:// address (http:// only for this PC).")
    return url


def chat_url(provider: str) -> str:
    """The chat-completions address of a provider's OpenAI-compatible API. An unknown provider raises
    UnsupportedProvider instead of quietly using another company's address."""
    custom = getattr(settings, "ai_base_url", "").strip()
    if custom:
        return _https_only(custom)
    p = (provider or "").strip().lower()
    if p == "ollama":
        return f"{ollama_base()}/v1/chat/completions"
    if p.startswith("gemini"):
        return GOOGLE_OPENAI_URL
    if p == "anthropic":
        return ANTHROPIC_OPENAI_URL
    if p in PROVIDER_URLS:
        return PROVIDER_URLS[p]
    known = ", ".join(sorted({*PROVIDER_URLS, "anthropic", "ollama"}))
    raise UnsupportedProvider(f"The AI provider '{provider}' is not supported. Set AGNOGUARD_AI_PROVIDER to one of: {known}.")


def chat_headers(provider: str, key: str) -> dict[str, str]:
    """The headers every OpenAI-compatible chat call sends: the key as a Bearer token, nothing else secret."""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if (provider or "").strip().lower() == "openrouter":
        headers["X-Title"] = "AgnoGuard"
    return headers

# Result of the last "Test key", kept in memory: it is about the key currently loaded.
_last_check: dict[str, bool | None] = {"verified": None}


def get_provider() -> str:
    return (settings.ai_provider or "openrouter").strip().lower()


def get_api_key() -> str | None:
    key = settings.ai_api_key.get_secret_value().strip() if settings.ai_api_key else ""
    return key or None


def get_model() -> str:
    provider = get_provider()
    model = settings.ai_model.strip()
    if provider == "google" and model.lower() == "gemini":
        return DEFAULT_MODELS["google"]
    return model or DEFAULT_MODELS.get(provider, "gpt-4o")


def status() -> dict:
    key = get_api_key()
    return {
        "provider": get_provider(),
        "providers": PROVIDERS,
        "model": get_model(),
        "configured": key is not None,
        "key_hint": mask_secret(key) if key else None,
        "verified": _last_check["verified"] if key else None,
        "updated_at": None,
    }


def set_verified(ok: bool | None) -> None:
    _last_check["verified"] = ok


async def verify_openrouter_key(api_key: str) -> tuple[bool | None, str]:
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get("https://openrouter.ai/api/v1/auth/key", headers={"Authorization": f"Bearer {api_key}"})
            if resp.status_code == 200:
                return True, "OpenRouter key is valid"
            if resp.status_code in (401, 403):
                return False, "Invalid OpenRouter API key"
            return None, f"OpenRouter returned status {resp.status_code}"
    except httpx.RequestError:
        return None, "Could not connect to OpenRouter"


async def verify_anthropic_key(api_key: str) -> tuple[bool | None, str]:
    client = anthropic.AsyncAnthropic(api_key=api_key, max_retries=0, timeout=15.0)
    try:
        await client.models.list(limit=1)
        return True, "Anthropic key is valid"
    except anthropic.AuthenticationError:
        return False, "Invalid Anthropic API key"
    except anthropic.PermissionDeniedError:
        return False, "Key does not have access"
    except anthropic.RateLimitError:
        return None, "Rate limited, try again shortly"
    except anthropic.APIConnectionError:
        return None, "Cannot reach Anthropic"
    except anthropic.APIStatusError as exc:
        return None, f"Anthropic error {exc.status_code}"
    finally:
        await client.close()


async def verify_ollama_key(api_key: str) -> tuple[bool | None, str]:
    """Lists the account's models: it needs a valid key, so it doubles as the key check."""
    try:
        base = ollama_base()
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"{base}/api/tags", headers={"Authorization": f"Bearer {api_key}"})
            if resp.status_code == 200:
                return True, "Ollama key is valid"
            if resp.status_code in (401, 403):
                return False, "Invalid Ollama API key"
            return None, f"Ollama returned status {resp.status_code}"
    except RuntimeError as exc:
        return False, str(exc)
    except httpx.RequestError:
        return None, "Could not connect to Ollama"


async def verify_openai_compatible_key(provider: str, api_key: str) -> tuple[bool | None, str]:
    """Check an OpenAI-compatible provider (e.g. Google Gemini, OpenAI, custom base URL) with a minimal completion."""
    url = chat_url(provider)
    model = get_model()
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                },
            )
            if resp.status_code == 200:
                return True, f"{provider} key is valid · model {model} available"
            detail = ""
            try:
                err = resp.json()
                if isinstance(err, list) and err:
                    err = err[0]
                if isinstance(err, dict):
                    detail = (err.get("error") or {}).get("message") or err.get("message") or ""
            except ValueError:
                detail = resp.text[:200].strip()
            suffix = f": {detail}" if detail else ""
            if resp.status_code in (401, 403):
                return False, f"Invalid {provider} API key{suffix}"
            if resp.status_code == 404:
                return False, f"Model '{model}' or endpoint not found for {provider}{suffix}"
            return None, f"{provider} returned status {resp.status_code}{suffix}"
    except httpx.RequestError:
        return None, f"Could not connect to {provider}"


async def verify_key(provider: str, api_key: str) -> tuple[bool | None, str]:
    if provider == "openrouter":
        ok, message = await verify_openrouter_key(api_key)
    elif provider == "anthropic":
        ok, message = await verify_anthropic_key(api_key)
    elif provider == "ollama":
        ok, message = await verify_ollama_key(api_key)
    else:
        return await verify_openai_compatible_key(provider, api_key)
    if ok:
        # A valid key isn't enough: the configured model must exist too.
        found = await model_exists(provider, api_key, get_model())
        if found is False:
            return False, f"Key works, but model '{get_model()}' isn't available. Change AGNOGUARD_AI_MODEL in backend/.env"
        if found:
            message += f" · model {get_model()} available"
    return ok, message


async def model_exists(provider: str, api_key: str, model: str) -> bool | None:
    """True/False, or None if it couldn't be checked."""
    try:
        if provider == "openrouter":
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get("https://openrouter.ai/api/v1/models")
                if r.status_code != 200:
                    return None
                return any(m.get("id") == model for m in r.json().get("data", []))
        if provider == "ollama":
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get(f"{ollama_base()}/api/tags", headers={"Authorization": f"Bearer {api_key}"})
                if r.status_code != 200:
                    return None
                return any(model in (m.get("name"), m.get("model")) for m in r.json().get("models", []))
        client = anthropic.AsyncAnthropic(api_key=api_key, max_retries=0, timeout=15.0)
        try:
            await client.models.retrieve(model)
            return True
        except anthropic.NotFoundError:
            return False
        finally:
            await client.close()
    except (httpx.HTTPError, anthropic.APIError, ValueError, RuntimeError):
        return None
