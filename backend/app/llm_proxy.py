"""The model relay for AI agents that run in containers (Browser Use).

The agent never gets the AI key. Each run gets a one-time token, valid only while the run lasts and
for a fixed number of model calls. The agent's requests reach POST /api/v1/llm-proxy/v1/chat/completions
(through its gateway); here the token is checked, the model is forced to the one set in backend/.env,
max_tokens is capped, and the request is sent to the provider with the real key.
"""

import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx

from . import ai_settings

PROVIDER_URLS = {
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/chat/completions",  # Anthropic's OpenAI-compatible endpoint
}
PROVIDER_URL: str | None = None  # tests point this at a scripted model
ALLOWED_FIELDS = {"messages", "tools", "tool_choice", "temperature", "max_tokens", "max_completion_tokens", "parallel_tool_calls", "response_format", "stop", "top_p"}
MAX_TOKENS = 4096
TIMEOUT_S = 180


@dataclass
class Grant:
    run_id: str
    calls_left: int
    expires: float
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0


_grants: dict[str, Grant] = {}
_lock = threading.Lock()


class ProxyError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def issue(run_id: str, max_calls: int, ttl_s: float) -> str:
    token = "agr_" + secrets.token_urlsafe(32)
    with _lock:
        _grants[token] = Grant(run_id, max_calls, time.monotonic() + ttl_s)
    return token


def revoke(token: str) -> Grant | None:
    with _lock:
        return _grants.pop(token, None)


def _take(token: str) -> Grant:
    with _lock:
        g = _grants.get(token)
        if g is None or time.monotonic() > g.expires:
            raise ProxyError(401, "Run token not valid")
        if g.calls_left <= 0:
            raise ProxyError(429, "This run used all its model calls")
        g.calls_left -= 1
        g.calls += 1
        return g


def complete(token: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Check the token, clean the request, call the provider with the real key."""
    if body.get("stream"):  # checked before a call is counted
        raise ProxyError(400, "Streaming isn't supported")
    grant = _take(token)
    key = ai_settings.get_api_key()
    if not key:
        raise ProxyError(503, "No AI key in backend/.env")
    clean = {k: v for k, v in body.items() if k in ALLOWED_FIELDS}
    clean["model"] = ai_settings.get_model()  # never the agent's choice
    clean["stream"] = False
    for k in ("max_tokens", "max_completion_tokens"):
        if isinstance(clean.get(k), int):
            clean[k] = min(clean[k], MAX_TOKENS)
    if "max_tokens" not in clean and "max_completion_tokens" not in clean:
        clean["max_tokens"] = MAX_TOKENS
    provider = ai_settings.get_provider()
    try:
        url = PROVIDER_URL or (ai_settings.chat_url("ollama") if provider == "ollama" else PROVIDER_URLS.get(provider, PROVIDER_URLS["openrouter"]))
    except RuntimeError as exc:  # an address that isn't https: the key is not sent
        raise ProxyError(503, str(exc)) from exc
    try:
        r = httpx.post(url, json=clean, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, timeout=TIMEOUT_S)
    except httpx.HTTPError as exc:
        raise ProxyError(502, f"Couldn't reach the AI provider: {type(exc).__name__}") from exc
    try:
        data = r.json()
    except ValueError:
        raise ProxyError(502, f"The AI provider answered HTTP {r.status_code} without JSON") from None
    usage = data.get("usage") if isinstance(data, dict) else None
    if isinstance(usage, dict):
        with _lock:
            grant.tokens_in += int(usage.get("prompt_tokens") or 0)
            grant.tokens_out += int(usage.get("completion_tokens") or 0)
    if isinstance(data, dict) and isinstance(data.get("error"), dict):  # never echo anything that could hold the key
        data = {"error": {"message": str(data["error"].get("message", ""))[:300].replace(key, "[REDACTED]"), "code": data["error"].get("code")}}
    return r.status_code, data
