"""Identity, sign-in, secret encryption and request guards.

Every request is made by a signed-in user (session cookie). Roles:
  admin  - everything, plus managing users
  tester - add products, run checks, start sandboxes, change product settings
  viewer - read only

The role rule is enforced in one place: `current_user` refuses any state-changing request
(POST/PUT/DELETE) from a viewer, so a new route can't forget it. Admin-only routes add
`require_admin`.
"""

import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db

ROLES = ("admin", "tester", "viewer")
COOKIE = "agnoguard_session"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass(frozen=True)
class User:
    id: str
    display_name: str
    roles: list[str] = field(default_factory=list)
    email: str | None = None
    organization_name: str | None = None
    organization_id: str = "org_default"

    @property
    def role(self) -> str:
        return self.roles[0] if self.roles else "viewer"


# ── Passwords ────────────────────────────────────────────────────────────────
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}
MIN_PASSWORD = 10


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT, maxmem=64 * 1024 * 1024, dklen=32)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${b64(salt)}${b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), maxmem=64 * 1024 * 1024, dklen=32)
        return hmac.compare_digest(got, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


_DUMMY_HASH = hash_password(secrets.token_hex(16))  # same work when the email is unknown


def check_password_rules(password: str) -> str | None:
    if len(password) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if len(password) > 200:
        return "Use at most 200 characters."
    return None


# ── Failed sign-in limit ─────────────────────────────────────────────────────
class LoginThrottle:
    """In 15 minutes: 5 wrong passwords for one email from one address, 20 from one address, or
    50 for one email from anywhere → wait. So one address can't lock a person out for everyone."""

    WINDOW_S, PER_PAIR, PER_IP, PER_EMAIL = 15 * 60, 5, 20, 50

    def __init__(self) -> None:
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        times = [t for t in self._fails.get(key, []) if now - t < self.WINDOW_S]
        self._fails[key] = times
        return times

    def wait_minutes(self, email: str, ip: str) -> int:
        now = time.monotonic()
        with self._lock:
            for key, limit in ((f"p:{email}|{ip}", self.PER_PAIR), (f"i:{ip}", self.PER_IP), (f"e:{email}", self.PER_EMAIL)):
                times = self._recent(key, now)
                if len(times) >= limit:
                    return max(1, int((self.WINDOW_S - (now - times[0])) // 60) + 1)
        return 0

    def failed(self, email: str, ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            for key in (f"p:{email}|{ip}", f"e:{email}", f"i:{ip}"):
                self._recent(key, now).append(now)

    def succeeded(self, email: str) -> None:
        with self._lock:
            for key in [k for k in self._fails if k == f"e:{email}" or k.startswith(f"p:{email}|")]:
                del self._fails[key]

    def reset(self) -> None:
        with self._lock:
            self._fails.clear()


throttle = LoginThrottle()


# ── Sessions ─────────────────────────────────────────────────────────────────
def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def create_session(db: Session, user_id: str) -> str:
    from .models import UserSession

    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    db.add(UserSession(token_hash=_token_hash(token), user_id=user_id, created_at=now, last_seen_at=now,
                       expires_at=now + timedelta(days=settings.session_max_days)))  # fmt: skip
    db.commit()
    return token


def end_session(db: Session, token: str | None) -> None:
    from .models import UserSession

    if token:
        db.query(UserSession).filter(UserSession.token_hash == _token_hash(token)).delete()
        db.commit()


def end_all_sessions(db: Session, user_id: str) -> None:
    """Sign out everywhere and revoke the user's CI tokens."""
    from .models import ApiToken, UserSession

    db.query(UserSession).filter(UserSession.user_id == user_id).delete()
    db.query(ApiToken).filter(ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None)).update({"revoked_at": datetime.now(UTC)})
    db.commit()


def session_user(db: Session, token: str | None):
    """The active user behind a session token, or None. Expired sessions are removed."""
    from .models import User as UserRow, UserSession

    if not token:
        return None
    s = db.get(UserSession, _token_hash(token))
    if s is None:
        return None
    now = datetime.now(UTC)
    if now >= _aware(s.expires_at) or now - _aware(s.last_seen_at) > timedelta(hours=settings.session_idle_hours):
        db.delete(s)
        db.commit()
        return None
    row = db.get(UserRow, s.user_id)
    if row is None or not row.active:
        return None
    if now - _aware(s.last_seen_at) > timedelta(minutes=1):
        s.last_seen_at = now
        db.commit()
    return row


def to_identity(row) -> User:
    org_id = getattr(row, "organization_id", None) or "org_default"
    return User(
        id=row.id,
        display_name=row.name,
        roles=[row.role],
        email=row.email,
        organization_name=getattr(row, "organization_name", "AgnoGuard"),
        organization_id=org_id,
    )


def signed_in_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Any signed-in user, whatever the request method (sign out, own password)."""
    from . import access  # late import: access depends on the models

    row = session_user(db, request.cookies.get(COOKIE))
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in.")
    user = to_identity(row)
    access.restrict(db, user)  # the same session the route uses
    return user


def current_user(request: Request, user: User = Depends(signed_in_user)) -> User:
    """A signed-in user; viewers may only read."""
    if request.method not in _SAFE_METHODS and user.role == "viewer":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Viewers can't change anything. Ask an admin for tester access.")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can do this.")
    return user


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
