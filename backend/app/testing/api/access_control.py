"""API Authentication & Authorization (BOLA / IDOR) security tests.

Implements OWASP API1:2023 (Broken Object Level Authorization) and OWASP API2:2023
(Broken Authentication) checks using explicit test account credentials — never bypassing auth.
"""

from __future__ import annotations

from typing import Any

import httpx

from ..redact import redact
from ..base import ResultData


def run_bola_and_auth_checks(
    client: httpx.Client,
    base_url: str,
    endpoint_template: str,
    *,
    user_a_token: str,
    user_b_id: str,
    user_b_marker: str | None = None,
) -> list[ResultData]:
    """Verify that protected endpoints reject unauthenticated calls and User A cannot read User B's object.

    `endpoint_template` should contain `{id}`, e.g. `/api/orders/{id}`.
    """
    results: list[ResultData] = []
    base = base_url.rstrip("/")
    target_path = endpoint_template.replace("{id}", str(user_b_id))
    url = f"{base}{target_path}"

    # 1. Missing authentication check (OWASP API2:2023)
    try:
        r_unauth = client.get(url, headers={})
        if r_unauth.status_code in (401, 403):
            results.append(
                ResultData(
                    name=f"Unauthenticated access blocked on {endpoint_template}",
                    status="passed",
                    code="OWASP-API2-AUTH",
                    description=f"GET {target_path} without token returned {r_unauth.status_code} as expected.",
                    standard_ref="OWASP-API2:2023",
                    validation_status="verified",
                )
            )
        elif r_unauth.status_code == 200:
            results.append(
                ResultData(
                    name=f"Missing authentication enforcement on {endpoint_template}",
                    status="failed",
                    severity="high",
                    code="OWASP-API2-NOAUTH",
                    description=f"GET {target_path} succeeded (HTTP 200) without an Authorization header.",
                    expected="401 or 403",
                    actual=f"HTTP {r_unauth.status_code}",
                    reproduction=f"curl -i {url}",
                    evidence=[redact(r_unauth.text[:300])],
                    standard_ref="OWASP-API2:2023",
                    validation_status="verified",
                )
            )
    except httpx.HTTPError as exc:
        results.append(
            ResultData(
                name=f"Unauthenticated check on {endpoint_template}",
                status="error",
                code="OWASP-API2-ERR",
                error=redact(str(exc))[:240],
                standard_ref="OWASP-API2:2023",
                validation_status="inconclusive",
            )
        )

    # 2. Cross-user BOLA / IDOR check (OWASP API1:2023)
    try:
        r_bola = client.get(url, headers={"Authorization": f"Bearer {user_a_token}"})
        body_text = r_bola.text or ""
        if r_bola.status_code in (401, 403, 404):
            results.append(
                ResultData(
                    name=f"Object-level authorization enforced on {endpoint_template}",
                    status="passed",
                    code="OWASP-API1-BOLA",
                    description=f"User A requesting User B resource ({target_path}) was denied with HTTP {r_bola.status_code}.",
                    standard_ref="OWASP-API1:2023",
                    validation_status="verified",
                )
            )
        elif r_bola.status_code == 200:
            leaked = True if not user_b_marker else (user_b_marker in body_text)
            if leaked:
                results.append(
                    ResultData(
                        name=f"Broken Object Level Authorization (BOLA/IDOR) on {endpoint_template}",
                        status="failed",
                        severity="high",
                        code="OWASP-API1-BOLA",
                        description=f"User A was able to read User B's resource at {target_path} (HTTP 200).",
                        expected="403 Forbidden (ownership check)",
                        actual=f"HTTP 200 with User B data",
                        reproduction=f"GET {target_path} with User A Bearer token",
                        evidence=[redact(body_text[:300])],
                        standard_ref="OWASP-API1:2023",
                        validation_status="verified",
                    )
                )
            else:
                results.append(
                    ResultData(
                        name=f"BOLA check inconclusive on {endpoint_template}",
                        status="inconclusive",
                        code="OWASP-API1-BOLA",
                        description=f"HTTP 200 returned, but expected User B marker was absent.",
                        standard_ref="OWASP-API1:2023",
                        validation_status="inconclusive",
                    )
                )
    except httpx.HTTPError as exc:
        results.append(
            ResultData(
                name=f"BOLA check on {endpoint_template}",
                status="error",
                code="OWASP-API1-ERR",
                error=redact(str(exc))[:240],
                standard_ref="OWASP-API1:2023",
                validation_status="inconclusive",
            )
        )

    return results
