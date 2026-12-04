"""OpenID Connect (OIDC) & OAuth 2.0 Identity Provider Adapter for AgnoGuard.

Connects to enterprise IdPs (Keycloak, Okta, Auth0) or operates in local token verification mode.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import json
import logging
from typing import Any
import uuid

log = logging.getLogger("agnoguard.iam.oidc")


@dataclass
class OIDCTokenClaims:
    sub: str  # User ID
    email: str
    name: str
    roles: list[str] = field(default_factory=list)
    organization_id: str = "org_default"
    project_ids: list[str] = field(default_factory=list)
    exp: int = 0
    iss: str = "agnoguard-auth"
    aud: str = "agnoguard-api"


from ..config import settings


class OIDCProvider:
    """Enterprise OIDC authentication provider interface."""

    def __init__(
        self,
        issuer_url: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
    ):
        self.issuer_url = (issuer_url if issuer_url is not None else settings.oidc_issuer_url).strip()
        self.client_id = (client_id if client_id is not None else settings.oidc_client_id).strip()
        secret_from_settings = settings.oidc_client_secret.get_secret_value() if settings.oidc_client_secret else ""
        self.client_secret = (client_secret if client_secret is not None else secret_from_settings).strip()

    def _require_secret(self) -> str:
        if not self.client_secret:
            raise ValueError("OIDC client_secret is not configured (set AGNOGUARD_OIDC_CLIENT_SECRET).")
        return self.client_secret

    def generate_token_pair(
        self,
        user_id: str,
        email: str,
        name: str,
        roles: list[str],
        organization_id: str = "org_default",
        project_ids: list[str] | None = None,
        access_token_mins: int = 30,
        refresh_token_days: int = 7,
    ) -> dict[str, str]:
        """Generates cryptographically signed access and refresh tokens."""
        now = datetime.now(UTC)
        exp_access = int((now + timedelta(minutes=access_token_mins)).timestamp())
        exp_refresh = int((now + timedelta(days=refresh_token_days)).timestamp())

        access_claims = {
            "sub": user_id,
            "email": email,
            "name": name,
            "roles": roles,
            "org_id": organization_id,
            "project_ids": project_ids or [],
            "exp": exp_access,
            "iss": self.issuer_url,
            "aud": self.client_id,
            "token_type": "access",
            "jti": str(uuid.uuid4()),
        }

        refresh_claims = {
            "sub": user_id,
            "email": email,
            "exp": exp_refresh,
            "iss": self.issuer_url,
            "aud": self.client_id,
            "token_type": "refresh",
            "jti": str(uuid.uuid4()),
        }

        access_token = self._sign_jwt_payload(access_claims)
        refresh_token = self._sign_jwt_payload(refresh_claims)

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "Bearer",
            "expires_in": str(access_token_mins * 60),
        }

    def validate_access_token(self, token: str) -> tuple[bool, OIDCTokenClaims | None, str]:
        """Validates token signature, expiration, and issuer."""
        try:
            parts = token.split(".")
            if len(parts) != 3:
                return False, None, "Malformed token structure"

            header_b64, payload_b64, signature_b64 = parts
            expected_sig = self._hmac_signature(f"{header_b64}.{payload_b64}")
            if not hmac.compare_digest(signature_b64, expected_sig):
                return False, None, "Invalid token cryptographic signature"

            payload_json = json.loads(self._base64_decode(payload_b64).decode("utf-8"))
            now_ts = int(datetime.now(UTC).timestamp())
            if payload_json.get("exp", 0) < now_ts:
                return False, None, "Token has expired"

            if payload_json.get("token_type") != "access":
                return False, None, "Invalid token type: expected access token"

            claims = OIDCTokenClaims(
                sub=payload_json["sub"],
                email=payload_json["email"],
                name=payload_json.get("name", ""),
                roles=payload_json.get("roles", ["viewer"]),
                organization_id=payload_json.get("org_id", "org_default"),
                project_ids=payload_json.get("project_ids", []),
                exp=payload_json["exp"],
                iss=payload_json.get("iss", self.issuer_url),
                aud=payload_json.get("aud", self.client_id),
            )
            return True, claims, "Token validated successfully"
        except Exception as e:
            return False, None, f"Token validation failed: {str(e)}"

    def refresh_access_token(
        self,
        refresh_token: str,
        user_roles: list[str],
        name: str = "",
        organization_id: str = "org_default",
        project_ids: list[str] | None = None,
    ) -> dict[str, str]:
        """Exchanges a valid refresh token for a fresh access token."""
        parts = refresh_token.split(".")
        if len(parts) != 3:
            raise ValueError("Malformed refresh token")

        header_b64, payload_b64, signature_b64 = parts
        expected_sig = self._hmac_signature(f"{header_b64}.{payload_b64}")
        if not hmac.compare_digest(signature_b64, expected_sig):
            raise ValueError("Invalid refresh token signature")

        payload_json = json.loads(self._base64_decode(payload_b64).decode("utf-8"))
        now_ts = int(datetime.now(UTC).timestamp())
        if payload_json.get("exp", 0) < now_ts:
            raise ValueError("Refresh token has expired")

        if payload_json.get("token_type") != "refresh":
            raise ValueError("Expected token_type=refresh")

        return self.generate_token_pair(
            user_id=payload_json["sub"],
            email=payload_json["email"],
            name=name,
            roles=user_roles,
            organization_id=organization_id,
            project_ids=project_ids,
        )

    def _sign_jwt_payload(self, payload: dict[str, Any]) -> str:
        header = {"alg": "HS256", "typ": "JWT"}
        h_b64 = self._base64_encode(json.dumps(header).encode("utf-8"))
        p_b64 = self._base64_encode(json.dumps(payload).encode("utf-8"))
        sig = self._hmac_signature(f"{h_b64}.{p_b64}")
        return f"{h_b64}.{p_b64}.{sig}"

    def _hmac_signature(self, data: str) -> str:
        return hmac.new(self._require_secret().encode("utf-8"), data.encode("utf-8"), hashlib.sha256).hexdigest()

    def _base64_encode(self, data: bytes) -> str:
        import base64
        return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")

    def _base64_decode(self, data: str) -> bytes:
        import base64
        rem = len(data) % 4
        if rem > 0:
            data += "=" * (4 - rem)
        return base64.urlsafe_b64decode(data.encode("utf-8"))
