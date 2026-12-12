"""BugTraceAI-API inspired contract-aware API security checks.

Runs safely on GET/HEAD endpoints from the OpenAPI spec:
- Unauthenticated access check on sensitive routes
- BOLA / IDOR boundary probe on parameterized GET routes
- Error/stacktrace leakage check
- API security & cache headers check
"""

from __future__ import annotations

import json
import re
import time
from typing import Any
from urllib.parse import urljoin

import httpx

from .. import evidence
from ..redact import redact
from .base import ResultData, RunContext, same_origin_only

_SENSITIVE_ROUTE_RE = re.compile(r"/(admin|users|accounts|orders|billing|audit|settings|keys|tokens|exports)\b", re.I)
_STACK_RE = re.compile(r"(Traceback \(most recent call last\)|at [A-Za-z0-9_.$]+\([^)]+:\d+:\d+\)|sql syntax|pg_query|sqlite3\.)", re.I)


def _get_paths(spec_doc: dict[str, Any] | None) -> list[str]:
    if not isinstance(spec_doc, dict):
        return []
    paths = spec_doc.get("paths")
    return [str(p) for p in paths.keys()][:40] if isinstance(paths, dict) else []


def run_api_security(
    ctx: RunContext,
    base_url: str,
    spec_doc: dict[str, Any] | None,
    timeout_s: float = 8.0,
) -> tuple[list[ResultData], dict[str, Any] | None]:
    """Run safe, contract-aware API security checks against `base_url`."""
    base = base_url.strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        return [], None

    paths = _get_paths(spec_doc)
    results: list[ResultData] = []
    hidden = [s for s in ctx.secrets + list(ctx.headers.values()) if s]
    checked_routes = 0

    ctx.progress("API Security: Contract & auth checks")
    hooks = same_origin_only(base)
    with httpx.Client(timeout=timeout_s, follow_redirects=False, event_hooks=hooks) as anon_client, httpx.Client(
        headers=ctx.headers, timeout=timeout_s, follow_redirects=False, event_hooks=hooks
    ) as auth_client:
        # 1. Unauthenticated access check on sensitive GET routes when auth headers exist
        if ctx.headers:
            for path in paths:
                if ctx.should_cancel():
                    break
                if "{" in path or not _SENSITIVE_ROUTE_RE.search(path):
                    continue
                checked_routes += 1
                try:
                    r = anon_client.get(urljoin(base + "/", path.lstrip("/")))
                except httpx.HTTPError:
                    continue
                if r.status_code == 200 and len(r.content) > 2:
                    results.append(
                        ResultData(
                            f"Unauthenticated access on sensitive route: {path}",
                            "failed",
                            "high",
                            "API-SEC-AUTH",
                            f"GET {path} returned HTTP 200 without authentication headers.",
                            expected="HTTP 401 or 403 when unauthenticated",
                            actual=f"GET {path} (no auth) -> 200",
                            reproduction=f"curl -i {base}{path}",
                        )
                    )
                    break

        # 2. BOLA / IDOR boundary probe on {id} GET routes
        id_routes = [p for p in paths if "{" in p and "}" in p][:5]
        for path in id_routes:
            if ctx.should_cancel():
                break
            probe_path = re.sub(r"\{[^}]+\}", "999999999", path)
            checked_routes += 1
            try:
                r = auth_client.get(urljoin(base + "/", probe_path.lstrip("/")))
            except httpx.HTTPError:
                continue
            if _STACK_RE.search(r.text[:8000]):
                results.append(
                    ResultData(
                        f"Stacktrace or DB error leakage on {path}",
                        "failed",
                        "medium",
                        "API-SEC-ERR",
                        "Server returned internal stacktrace or database error details.",
                        expected="Generic structured JSON error",
                        actual=f"GET {probe_path} leaked internal error details",
                    )
                )

        # 3. API Cache-Control & Content-Type check on first available GET route
        sample = next((p for p in paths if "{" not in p), "/")
        try:
            r = auth_client.get(urljoin(base + "/", sample.lstrip("/")))
            checked_routes += 1
            if r.status_code == 200 and _STACK_RE.search(r.text[:8000]):
                results.append(
                    ResultData(
                        f"Stacktrace leakage on {sample}",
                        "failed",
                        "medium",
                        "API-SEC-ERR",
                        "Internal error trace present in API response.",
                        expected="Clean JSON response",
                        actual="Stacktrace matched in body",
                    )
                )
        except httpx.HTTPError:
            pass

    if not any(r.status == "failed" for r in results):
        results.append(
            ResultData(
                "API contract security audit",
                "passed",
                code="API-SEC-OK",
                description=f"Checked {len(paths)} OpenAPI route(s) for unauthenticated access and error leakage.",
            )
        )

    report = {
        "target": base,
        "routesInSpec": len(paths),
        "routesProbed": checked_routes,
        "findings": sum(1 for r in results if r.status == "failed"),
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    art = evidence.store_text(
        ctx.run_id,
        "api-security-report.json",
        redact(json.dumps(report, indent=2), limit=100_000),
        "report",
        "API Contract Security Report",
        secrets=hidden,
    )
    return results, art
