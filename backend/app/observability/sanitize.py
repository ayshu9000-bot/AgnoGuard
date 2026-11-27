"""What may be stored in an event, a span or a log line.

Secrets are redacted. Model prompts, replies and hidden reasoning are never recorded: AgnoGuard
shows plans, decisions, short summaries and what actually ran.
"""

from __future__ import annotations

import re
from typing import Any

from ..testing.redact import redact

MAX_STRING = 2000
MAX_ITEMS = 100
MAX_DEPTH = 8

_SENSITIVE_KEYS = ("api_key", "apikey", "secret", "password", "passwd", "token", "authorization", "credential", "cookie", "private_key")
# Exact keys (case and underscores ignored) that hold raw model text or hidden reasoning.
_PRIVATE_KEYS = {"thinking", "chainofthought", "reasoningcontent", "reasoningdetails", "scratchpad", "messages", "prompt", "systemprompt", "completion", "rawreply", "rawresponse"}
_THINKING_BLOCK = re.compile(r"(?is)<(thinking|reasoning|scratchpad)>.*?(</\1>|$)")


def clean_text(text: str, limit: int = MAX_STRING) -> str:
    return redact(_THINKING_BLOCK.sub("[reasoning omitted]", text), limit=limit) or ""


def sanitize(value: Any, _depth: int = 0) -> Any:
    if isinstance(value, str):
        return clean_text(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if _depth >= MAX_DEPTH:
        return "[nested too deeply]"
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in list(value.items())[:MAX_ITEMS]:
            name = str(k)
            low = name.lower()
            if low.replace("_", "") in _PRIVATE_KEYS:
                out[name] = "[omitted]"
            # Numbers and flags under such a key are counts (inputTokens, hasSecrets), not secrets.
            elif any(s in low for s in _SENSITIVE_KEYS) and not (v is None or isinstance(v, (bool, int, float))):
                out[name] = "[REDACTED]"
            else:
                out[name] = sanitize(v, _depth + 1)
        return out
    if isinstance(value, (list, tuple, set)):
        return [sanitize(v, _depth + 1) for v in list(value)[:MAX_ITEMS]]
    return clean_text(str(value))
