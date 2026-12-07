"""Runtime mobile security checks: Logcat secret leakage, local storage plaintext inspection,
and observed network cleartext/token-in-URL checks.

All captured outputs are scrubbed with `redact.redact` before being persisted or returned.
"""

from __future__ import annotations

import re
import subprocess
from typing import Any

from ..redact import redact
from ..base import ResultData

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Bearer token in logs", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I)),
    ("JWT token in logs", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b")),
    ("Password/secret key-value in logs", re.compile(r"\b(password|passwd|pwd|api_key|apikey|access_token|refresh_token|secret)\s*[:=]\s*[^\s,;]{4,}", re.I)),
]

_STORAGE_SECRET_RE = re.compile(
    r'name="(password|passwd|pin|secret|token|access_token|refresh_token|jwt|api_key)"[^>]*>([^<]{3,})<',
    re.I,
)
_CLEARTEXT_HTTP_RE = re.compile(r"http://(?!localhost|127\.0\.0\.1|10\.0\.2\.2)[A-Za-z0-9._:-]+(?:/[^\s\"']*)?", re.I)
_TOKEN_IN_URL_RE = re.compile(r"https?://[^\s\"']*[?&](token|access_token|api_key|secret|password|auth)=[^&\s\"']+", re.I)


def inspect_logcat_output(raw_log: str, package: str) -> list[ResultData]:
    """Scan Android logcat lines for leaked tokens, passwords, or JWTs."""
    if not raw_log.strip():
        return []
    hits: list[str] = []
    for label, pat in _SECRET_PATTERNS:
        for m in pat.finditer(raw_log):
            snippet = redact(m.group(0))[:120]
            hits.append(f"{label}: {snippet}")
            if len(hits) >= 10:
                break
        if len(hits) >= 10:
            break
    if not hits:
        return [
            ResultData(
                name="Runtime Logcat secret leakage check",
                status="passed",
                code="MOBILE-LOGCAT-CLEAN",
                description=f"No bearer tokens, JWTs, or password patterns found in logcat for {package}.",
                standard_ref="MASVS-STORAGE-2",
                validation_status="verified",
            )
        ]
    return [
        ResultData(
            name="Sensitive data exposed in Android Logcat",
            status="failed",
            severity="high",
            code="MOBILE-LOGCAT-LEAK",
            description=f"Detected {len(hits)} sensitive pattern(s) in logcat for {package}.",
            actual="; ".join(hits[:5]),
            reproduction=f"adb logcat -d | grep {package}",
            evidence=[redact(h) for h in hits[:5]],
            standard_ref="MASVS-STORAGE-2",
            validation_status="verified",
        )
    ]


def capture_and_scan_logcat(
    adb_path: str,
    serial: str,
    package: str,
    env: dict[str, str],
) -> list[ResultData]:
    """Capture `adb -s <serial> logcat -d -t 400` and scan for secret leakage."""
    try:
        proc = subprocess.run(
            [adb_path, "-s", serial, "logcat", "-d", "-t", "400"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=15,
        )
        if proc.returncode != 0:
            return []
        lines = [ln for ln in proc.stdout.splitlines() if not package or package in ln or "Bearer" in ln or "eyJ" in ln]
        return inspect_logcat_output("\n".join(lines), package)
    except (OSError, subprocess.TimeoutExpired):
        return []


def inspect_storage_files(files: dict[str, str], package: str) -> list[ResultData]:
    """Inspect captured app SharedPreferences / local storage XML files for plaintext secrets."""
    findings: list[ResultData] = []
    for path, content in files.items():
        matches = _STORAGE_SECRET_RE.findall(content or "")
        if matches:
            keys = sorted({m[0] for m in matches})
            findings.append(
                ResultData(
                    name="Plaintext credentials or tokens in local storage",
                    status="failed",
                    severity="high",
                    code="MOBILE-STORAGE-PLAINTEXT",
                    description=f"Found plaintext secret key(s) ({', '.join(keys[:6])}) in {path} for {package}. Use EncryptedSharedPreferences / Android Keystore.",
                    reproduction=path,
                    standard_ref="MASVS-STORAGE-1",
                    validation_status="verified",
                )
            )
    return findings


def inspect_network_traffic(entries: list[dict[str, Any]]) -> list[ResultData]:
    """Analyze captured HTTP(S) request records for cleartext traffic and tokens in URLs."""
    results: list[ResultData] = []
    cleartext_urls: list[str] = []
    token_urls: list[str] = []
    for entry in entries:
        url = str(entry.get("url") or "")
        if _CLEARTEXT_HTTP_RE.match(url):
            cleartext_urls.append(redact(url)[:120])
        if _TOKEN_IN_URL_RE.match(url):
            token_urls.append(redact(url)[:120])

    if cleartext_urls:
        results.append(
            ResultData(
                name="Cleartext HTTP network traffic observed",
                status="failed",
                severity="high",
                code="MOBILE-NET-CLEARTEXT",
                description=f"Observed {len(cleartext_urls)} cleartext http:// request(s) during mobile execution.",
                actual="; ".join(cleartext_urls[:5]),
                standard_ref="MASVS-NETWORK-1",
                validation_status="verified",
            )
        )
    if token_urls:
        results.append(
            ResultData(
                name="Sensitive token or credential passed in URL query string",
                status="failed",
                severity="medium",
                code="MOBILE-NET-TOKEN-URL",
                description="Observed authentication token or secret in URL query parameters (logged by proxies/servers).",
                actual="; ".join(token_urls[:5]),
                standard_ref="MASVS-NETWORK-1",
                validation_status="verified",
            )
        )
    return results
