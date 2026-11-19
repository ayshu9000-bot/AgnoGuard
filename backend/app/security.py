"""Identity, secret encryption and request guards.

V1 runs in single-user local mode: the API binds to 127.0.0.1 and every request
acts as the local admin. All endpoints still depend on `current_user`, so real
login can replace it without touching the routes.
"""

import os
from dataclasses import dataclass, field

from cryptography.fernet import Fernet, InvalidToken

from .config import settings


@dataclass(frozen=True)
class User:
    id: str
    display_name: str
    roles: list[str] = field(default_factory=list)
    email: str | None = None
    organization_name: str | None = None


LOCAL_ADMIN = User(id="local-admin", display_name="Local admin", roles=["admin"], organization_name="AgnoGuard")


def current_user() -> User:
    return LOCAL_ADMIN


# ── Secret encryption ────────────────────────────────────────────────────────
_fernet: Fernet | None = None


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        path = settings.secret_key_file
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(Fernet.generate_key())
        _fernet = Fernet(path.read_bytes().strip())
    return _fernet


def encrypt(value: str) -> str:
    return _get_fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str | None:
    try:
        return _get_fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return None


def mask_secret(value: str) -> str:
    return f"…{value[-4:]}" if len(value) >= 8 else "…"
