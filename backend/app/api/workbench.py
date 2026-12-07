"""Security Workbench API: AIRepeater, JWT Auditor, Headers/CORS, Discovery, and ModelLab."""

from __future__ import annotations

import base64
import json
import re
import time
from typing import Any, Literal
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from .. import ai_client, ai_settings
from ..security import User, current_user

router = APIRouter(prefix="/workbench", tags=["workbench"])

_BLOCKED_HOSTS = {"metadata.google.internal", "metadata", "169.254.169.254", "fd00:ec2::254"}
_URL_RE = re.compile(r"""(?:href|src|action|fetch|axios\.\w+)\s*[=:(]\s*['"]([^'"]{2,180})['"]""", re.I)


def _validate_url(url: str) -> str:
    clean = url.strip()
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Enter a valid http:// or https:// URL.")
    host = (parsed.hostname or "").lower()
    if host in _BLOCKED_HOSTS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Target host is blocked.")
    return clean


class RepeaterIn(BaseModel):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"] = "GET"
    url: str
    headers: dict[str, str] = Field(default_factory=dict)
    body: str = ""
    timeout_seconds: float = Field(10.0, ge=1.0, le=30.0)


@router.post("/repeater")
def run_repeater(body: RepeaterIn, _: User = Depends(current_user)) -> dict[str, Any]:
    url = _validate_url(body.url)
    t0 = time.monotonic()
    try:
        with httpx.Client(timeout=body.timeout_seconds, follow_redirects=False) as client:
            resp = client.request(
                body.method,
                url,
                headers=body.headers,
                content=body.body.encode("utf-8") if body.body and body.method not in ("GET", "HEAD") else None,
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Request failed: {exc}") from exc

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    text = resp.text[:100_000]
    return {
        "statusCode": resp.status_code,
        "elapsedMs": elapsed_ms,
        "headers": dict(resp.headers),
        "body": text,
        "sizeBytes": len(resp.content),
    }


class JwtIn(BaseModel):
    token: str = Field(min_length=5, max_length=10_000)


@router.post("/jwt-audit")
def audit_jwt(body: JwtIn, _: User = Depends(current_user)) -> dict[str, Any]:
    parts = body.token.strip().split(".")
    if len(parts) < 2:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid JWT format (expected header.payload[.signature]).")

    def _decode(seg: str) -> dict[str, Any]:
        padded = seg + "=" * (-len(seg) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="replace")
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {"value": obj}

    try:
        header = _decode(parts[0])
        payload = _decode(parts[1])
    except Exception as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Could not decode JWT: {exc}") from exc

    issues: list[dict[str, str]] = []
    alg = str(header.get("alg", "")).lower()
    if alg == "none" or not alg:
        issues.append({"severity": "high", "message": "Algorithm is 'none' or missing (signature bypass risk)."})
    elif alg.startswith("hs"):
        issues.append({"severity": "info", "message": f"Uses symmetric {alg.upper()} — verify secret strength."})
    if len(parts) < 3 or not parts[2].strip():
        issues.append({"severity": "high", "message": "Missing JWT signature segment."})
    exp = payload.get("exp")
    if exp is None:
        issues.append({"severity": "medium", "message": "No 'exp' (expiration) claim present."})
    elif isinstance(exp, (int, float)) and exp < time.time():
        issues.append({"severity": "low", "message": "Token is expired."})

    return {"header": header, "payload": payload, "issues": issues}


class UrlIn(BaseModel):
    url: str


_SEC_HEADERS = (
    ("strict-transport-security", "high", "Missing Strict-Transport-Security (HSTS)"),
    ("content-security-policy", "medium", "Missing Content-Security-Policy (CSP)"),
    ("x-content-type-options", "low", "Missing X-Content-Type-Options: nosniff"),
    ("x-frame-options", "low", "Missing X-Frame-Options"),
    ("referrer-policy", "low", "Missing Referrer-Policy"),
    ("permissions-policy", "low", "Missing Permissions-Policy"),
)


@router.post("/headers-audit")
def audit_headers(body: UrlIn, _: User = Depends(current_user)) -> dict[str, Any]:
    url = _validate_url(body.url)
    try:
        with httpx.Client(timeout=10.0, follow_redirects=False) as client:
            resp = client.get(url, headers={"Origin": "https://evil.example"})
    except httpx.HTTPError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Request failed: {exc}") from exc

    hdrs = {k.lower(): v for k, v in resp.headers.items()}
    findings: list[dict[str, str]] = []
    for key, sev, msg in _SEC_HEADERS:
        if key not in hdrs:
            findings.append({"severity": sev, "header": key, "status": "missing", "message": msg})
        else:
            findings.append({"severity": "ok", "header": key, "status": "present", "message": hdrs[key][:200]})

    acao = hdrs.get("access-control-allow-origin", "")
    acac = hdrs.get("access-control-allow-credentials", "").lower()
    cors_status = "reflected-with-credentials" if acao == "https://evil.example" and acac == "true" else "wildcard" if acao == "*" else "restricted"
    return {
        "statusCode": resp.status_code,
        "corsStatus": cors_status,
        "findings": findings,
    }


@router.post("/discover")
def discover_surface(body: UrlIn, _: User = Depends(current_user)) -> dict[str, Any]:
    url = _validate_url(body.url)
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True) as client:
            resp = client.get(url)
    except httpx.HTTPError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Request failed: {exc}") from exc

    links: set[str] = set()
    api_routes: set[str] = set()
    scripts: set[str] = set()
    for match in _URL_RE.findall(resp.text[:150_000]):
        full = urljoin(url, match)
        if not full.startswith(origin):
            continue
        if full.endswith(".js") or ".js?" in full:
            scripts.add(full)
        elif "/api/" in full or full.endswith(".json"):
            api_routes.add(full)
        else:
            links.add(full)

    return {
        "statusCode": resp.status_code,
        "links": sorted(links)[:50],
        "apiRoutes": sorted(api_routes)[:50],
        "scripts": sorted(scripts)[:50],
    }


class ModelLabIn(BaseModel):
    prompt: str = Field(min_length=2, max_length=4000)
    models: list[str] = Field(default_factory=list, max_length=5)


@router.post("/model-lab")
def run_model_lab(body: ModelLabIn, _: User = Depends(current_user)) -> dict[str, Any]:
    cfg = ai_settings.status()
    if not cfg.get("configured"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "AI provider key is not configured in backend/.env.")
    models = body.models or [cfg.get("model") or "default"]
    results: list[dict[str, Any]] = []
    for model_name in models:
        t0 = time.monotonic()
        try:
            reply = ai_client.complete(
                "You are a concise application security assistant.",
                body.prompt,
                model_override=None if model_name == "default" else model_name,
            )
            results.append({
                "model": model_name,
                "latencyMs": int((time.monotonic() - t0) * 1000),
                "output": (reply.text if hasattr(reply, "text") else str(reply))[:2000],
                "error": None,
            })
        except Exception as exc:
            results.append({
                "model": model_name,
                "latencyMs": int((time.monotonic() - t0) * 1000),
                "output": "",
                "error": str(exc)[:300],
            })
    return {"results": results}
