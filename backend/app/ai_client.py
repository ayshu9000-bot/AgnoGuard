"""One way to ask the configured AI model (OpenRouter or Anthropic) a question.

The key comes from backend/.env and only ever goes to the provider. Callers send text they have
already redacted. Every failure raises RuntimeError with a message saying what to change.
"""

import anthropic
import httpx

from . import ai_settings

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


def chat(system: str, prompt: str, max_tokens: int = 1024, timeout_s: float = 60.0) -> tuple[str, str]:
    """Returns (reply text, model used)."""
    key, model = ai_settings.get_api_key(), ai_settings.get_model()
    if not key:
        raise RuntimeError("No AI key in backend/.env")
    if ai_settings.get_provider() == "anthropic":
        client = anthropic.Anthropic(api_key=key, max_retries=1, timeout=timeout_s)
        try:
            msg = client.messages.create(model=model, max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": prompt}])
        except anthropic.NotFoundError as exc:
            raise RuntimeError(f"Model '{model}' isn't available. Change AGNOGUARD_AI_MODEL in backend/.env") from exc
        except anthropic.AuthenticationError as exc:
            raise RuntimeError("The AI key was refused. Check AGNOGUARD_AI_API_KEY in backend/.env") from exc
        except anthropic.APIError as exc:
            raise RuntimeError(f"AI provider error: {type(exc).__name__}") from exc
        return "".join(b.text for b in msg.content if b.type == "text"), model
    provider = ai_settings.get_provider()
    headers = {"Authorization": f"Bearer {key}"}
    if provider == "openrouter":
        headers["X-Title"] = "AgnoGuard"
    url = ai_settings.chat_url(provider)  # https only (raises otherwise); the key goes nowhere else
    try:
        r = httpx.post(
            url,
            headers=headers,
            json={"model": model, "max_tokens": max_tokens, "temperature": 0, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]},
            timeout=timeout_s,
        )
    except httpx.HTTPError as exc:
        raise RuntimeError("Couldn't reach the AI provider") from exc
    if r.status_code == 404 or (r.status_code == 400 and "model" in r.text.lower()):
        raise RuntimeError(f"Model '{model}' isn't available. Change AGNOGUARD_AI_MODEL in backend/.env")
    if r.status_code in (401, 403):
        raise RuntimeError("The AI key was refused. Check AGNOGUARD_AI_API_KEY in backend/.env")
    if r.status_code == 402:
        if provider == "ollama":
            raise RuntimeError("Ollama Cloud has no usage credit. Add credit or a plan at ollama.com/plans")
        raise RuntimeError("No credit left on the AI account")
    if r.status_code != 200:
        raise RuntimeError(f"AI provider returned {r.status_code}")
    try:
        return r.json()["choices"][0]["message"]["content"] or "", model
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("The AI reply couldn't be read") from exc
