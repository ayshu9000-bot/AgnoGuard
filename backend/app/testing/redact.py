"""Strip secrets from anything stored as evidence or shown in reports."""

import re

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Header values: Authorization, Cookie, API keys, tokens
    (re.compile(r"(?i)\b(authorization|proxy-authorization|cookie|set-cookie|x-api-key|api-key|x-auth-token|aws_secret_access_key|aws_access_key_id|secret_key|private_key)(\s*[:=]\s*)([^\r\n'\"]+)"), r"\1\2[REDACTED]"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer [REDACTED]"),
    (re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}"), "sk-ant-[REDACTED]"),
    # Other provider keys: OpenRouter (sk-or-v1-…), OpenAI (sk-…, sk-proj-…), Langfuse (sk-lf-…)
    (re.compile(r"\bsk-(?!ant-)(?:[A-Za-z0-9]+-)*[A-Za-z0-9_]{16,}"), "sk-[REDACTED]"),
    # JSON Web Tokens
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), "[REDACTED_JWT]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"\b(ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{16,}"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    # JSON-ish secrets: "password": "x", "token": "x", "secret": "x"
    (re.compile(r'(?i)("(?:password|passwd|secret|token|access_token|refresh_token|api_key|apikey|client_secret)"\s*:\s*")([^"]*)(")'), r"\1[REDACTED]\3"),
    # URL credentials: scheme://user:pass@host
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@"), r"\1[REDACTED]@"),
]

MAX_FIELD = 8_000


def redact(text: str | None, limit: int = MAX_FIELD) -> str | None:
    if text is None:
        return None
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    if len(text) > limit:
        text = text[:limit] + "\n… (truncated)"
    return text
