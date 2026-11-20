"""AI model settings, read from backend/.env (AGNOGUARD_AI_PROVIDER / _AI_MODEL / _AI_API_KEY).

The key never leaves the backend: the API only returns a short hint (last 4 characters).
Change it by editing backend/.env and restarting the backend.
"""

import anthropic
import httpx

from .config import settings
from .security import mask_secret

PROVIDERS = [
    {"id": "openrouter", "label": "OpenRouter"},
    {"id": "anthropic", "label": "Anthropic"},
]
DEFAULT_MODELS = {
    "openrouter": "anthropic/claude-sonnet-4.5",
    "anthropic": "claude-opus-5-5",
}

# Result of the last "Test key", kept in memory: it is about the key currently loaded.
_last_check: dict[str, bool | None] = {"verified": None}


def get_provider() -> str:
    return settings.ai_provider


def get_api_key() -> str | None:
    key = settings.ai_api_key.get_secret_value().strip() if settings.ai_api_key else ""
    return key or None


def get_model() -> str:
    return settings.ai_model.strip() or DEFAULT_MODELS[settings.ai_provider]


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


async def verify_key(provider: str, api_key: str) -> tuple[bool | None, str]:
    if provider == "openrouter":
        ok, message = await verify_openrouter_key(api_key)
    elif provider == "anthropic":
        ok, message = await verify_anthropic_key(api_key)
    else:
        return False, f"Unsupported provider: {provider}"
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
        client = anthropic.AsyncAnthropic(api_key=api_key, max_retries=0, timeout=15.0)
        try:
            await client.models.retrieve(model)
            return True
        except anthropic.NotFoundError:
            return False
        finally:
            await client.close()
    except (httpx.HTTPError, anthropic.APIError, ValueError):
        return None
