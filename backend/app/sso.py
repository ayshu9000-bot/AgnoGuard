"""Company sign-in: OpenID Connect authorization code flow with PKCE.

Nothing from the browser is trusted until the ID token's signature (RS256 or ES256, with the
provider's published key), issuer, audience, expiry and nonce all check out.
"""

import base64
import hashlib
import secrets
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
import jwt

from .config import settings

_ALGORITHMS = ["RS256", "ES256"]
_TIMEOUT = 10.0


class SsoError(Exception):
    """Safe to show to the person signing in."""


def enabled() -> bool:
    return bool(settings.oidc_issuer_url and settings.oidc_client_id and settings.oidc_redirect_url)


def _secure(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1")):
        raise SsoError("The identity provider must use https.")
    return url


def _get_json(url: str) -> dict[str, Any]:
    try:
        response = httpx.get(_secure(url), timeout=_TIMEOUT)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise SsoError("Can't reach the company sign-in service.") from exc


def _provider() -> dict[str, Any]:
    issuer = settings.oidc_issuer_url.rstrip("/")
    found = _get_json(f"{issuer}/.well-known/openid-configuration")
    if str(found.get("issuer", "")).rstrip("/") != issuer:
        raise SsoError("The identity provider's issuer doesn't match the configured one.")
    return found


def start() -> tuple[str, dict[str, str]]:
    """(where to send the browser, what to remember until it comes back)."""
    provider = _provider()
    pending = {"state": secrets.token_urlsafe(24), "nonce": secrets.token_urlsafe(24), "verifier": secrets.token_urlsafe(48)}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(pending["verifier"].encode()).digest()).decode().rstrip("=")
    query = urlencode({
        "response_type": "code", "client_id": settings.oidc_client_id, "redirect_uri": settings.oidc_redirect_url,
        "scope": "openid email profile", "state": pending["state"], "nonce": pending["nonce"],
        "code_challenge": challenge, "code_challenge_method": "S256",
    })  # fmt: skip
    return f"{_secure(provider['authorization_endpoint'])}?{query}", pending


def finish(code: str, pending: dict[str, str]) -> dict[str, Any]:
    """Exchange the code and return the verified ID token claims."""
    provider = _provider()
    form = {
        "grant_type": "authorization_code", "code": code, "redirect_uri": settings.oidc_redirect_url,
        "client_id": settings.oidc_client_id, "code_verifier": pending["verifier"],
    }  # fmt: skip
    if settings.oidc_client_secret:
        form["client_secret"] = settings.oidc_client_secret.get_secret_value()
    try:
        response = httpx.post(_secure(provider["token_endpoint"]), data=form, timeout=_TIMEOUT)
        response.raise_for_status()
        id_token = response.json()["id_token"]
        header = jwt.get_unverified_header(id_token)
        keys = _get_json(provider["jwks_uri"])["keys"]
        key = next(k for k in keys if k.get("kid") == header.get("kid"))
        claims = jwt.decode(
            id_token, jwt.PyJWK(key).key, algorithms=_ALGORITHMS, audience=settings.oidc_client_id,
            issuer=provider["issuer"], options={"require": ["exp", "iat", "sub", "iss", "aud"]}, leeway=60,
        )  # fmt: skip
    except (httpx.HTTPError, jwt.PyJWTError, KeyError, ValueError, StopIteration) as exc:
        raise SsoError("The company sign-in couldn't be verified. Try again.") from exc
    if not secrets.compare_digest(str(claims.get("nonce", "")), pending["nonce"]):
        raise SsoError("The company sign-in couldn't be verified. Try again.")
    return claims
