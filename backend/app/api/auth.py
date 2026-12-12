"""Sign-in, sign-out, first-run setup, own password, and user management (admins)."""

import json
import re
import secrets
import threading
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit, sso
from ..config import settings
from ..db import get_db
from ..models import User as UserRow, utcnow
from ..schemas import AuthStatusOut, CurrentUserOut, ListResponse, LoginIn, PasswordIn, SetupIn, UserIn, UserOut, UserUpdateIn
from ..security import (
    COOKIE,
    User,
    _DUMMY_HASH,
    check_password_rules,
    create_session,
    decrypt,
    encrypt,
    end_all_sessions,
    end_session,
    hash_password,
    require_admin,
    session_user,
    signed_in_user,
    throttle,
    to_identity,
    verify_password,
)

router = APIRouter(tags=["auth"])

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_setup_lock = threading.Lock()


def _me(u: User) -> CurrentUserOut:
    return CurrentUserOut(id=u.id, display_name=u.display_name, email=u.email, organization_name=u.organization_name, roles=u.roles)


def _email(value: str) -> str:
    email = value.strip().lower()
    if not _EMAIL.match(email):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Enter a valid email address.")
    return email


def _password(value: str) -> str:
    if problem := check_password_rules(value):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    return value


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE, token, max_age=settings.session_max_days * 86400, httponly=True, samesite="strict",
        secure=settings.cookie_secure, path="/api",
    )  # fmt: skip


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def _user_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(UserRow)) or 0


@router.get("/auth/status", response_model=AuthStatusOut)
def auth_status(request: Request, db: Session = Depends(get_db)) -> AuthStatusOut:
    row = session_user(db, request.cookies.get(COOKIE))
    return AuthStatusOut(setup_needed=_user_count(db) == 0, user=_me(to_identity(row)) if row else None, sso_enabled=sso.enabled())


# ── Company sign-in (OpenID Connect) ─────────────────────────────────────────
_SSO_COOKIE = "agnoguard_sso"
_SSO_PATH = "/api/v1/auth/oidc"


def _sso_failed(message: str) -> RedirectResponse:
    response = RedirectResponse("/?" + urlencode({"ssoError": message}), status.HTTP_303_SEE_OTHER)
    response.delete_cookie(_SSO_COOKIE, path=_SSO_PATH)
    return response


@router.get("/auth/oidc/login")
def sso_login() -> RedirectResponse:
    if not sso.enabled():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company sign-in is not set up.")
    try:
        url, pending = sso.start()
    except sso.SsoError as exc:
        return _sso_failed(str(exc))
    response = RedirectResponse(url, status.HTTP_303_SEE_OTHER)
    # Lax, not strict: the browser must send it back when the provider redirects here.
    response.set_cookie(_SSO_COOKIE, encrypt(json.dumps(pending)), max_age=600, httponly=True, samesite="lax", secure=settings.cookie_secure, path=_SSO_PATH)
    return response


@router.get("/auth/oidc/callback")
def sso_callback(request: Request, code: str = "", state: str = "", db: Session = Depends(get_db)) -> RedirectResponse:
    if not sso.enabled():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company sign-in is not set up.")
    sealed = decrypt(request.cookies.get(_SSO_COOKIE) or "")
    pending = json.loads(sealed) if sealed else None
    if not pending or not code or not secrets.compare_digest(state.encode(), pending["state"].encode()):
        return _sso_failed("The sign-in expired. Try again.")
    try:
        claims = sso.finish(code, pending)
        row = _sso_user(db, claims, request)
    except sso.SsoError as exc:
        audit.record(db, "anonymous", "auth.sso.failed", detail={"reason": str(exc)}, request=request)
        return _sso_failed(str(exc))
    row.last_login_at = utcnow()
    db.commit()
    audit.record(db, row.id, "auth.sso", "user", row.id, request=request)
    response = RedirectResponse("/", status.HTTP_303_SEE_OTHER)
    response.delete_cookie(_SSO_COOKIE, path=_SSO_PATH)
    _set_cookie(response, create_session(db, row.id))
    return response


def _sso_user(db: Session, claims: dict, request: Request) -> UserRow:
    """The account for these claims: linked before, or matched once by a verified email."""
    subject = f"{claims['iss']}|{claims['sub']}"
    row = db.scalar(select(UserRow).where(UserRow.sso_subject == subject))
    if row is None:
        email = str(claims.get("email", "")).strip().lower()
        if not _EMAIL.match(email) or claims.get("email_verified") is not True:
            raise sso.SsoError("Your company account has no verified email address.")
        row = db.scalar(select(UserRow).where(UserRow.email == email))
        if row is not None and row.sso_subject:
            raise sso.SsoError("This email is linked to a different company account. Ask an admin.")
        if row is None:
            if not settings.oidc_auto_create or _user_count(db) == 0:
                raise sso.SsoError("You don't have an AgnoGuard account yet. Ask an admin to add you.")
            name = str(claims.get("name") or email.split("@")[0])[:120]
            row = UserRow(name=name, email=email, password_hash=hash_password(secrets.token_urlsafe(48)), role="viewer")
            db.add(row)
        row.sso_subject = subject
        db.commit()
        audit.record(db, row.id, "auth.sso.link", "user", row.id, {"email": email}, request)
    if not row.active:
        raise sso.SsoError("Your account is turned off. Ask an admin.")
    return row


@router.post("/auth/setup", response_model=CurrentUserOut, status_code=status.HTTP_201_CREATED)
def setup(body: SetupIn, request: Request, response: Response, db: Session = Depends(get_db)) -> CurrentUserOut:
    """First run only: create the first admin account."""
    email, password = _email(body.email), _password(body.password)
    with _setup_lock:  # two people submitting at once still get only one admin
        if _user_count(db) > 0:
            raise HTTPException(status.HTTP_409_CONFLICT, "Setup is already done. Sign in instead.")
        row = UserRow(name=body.name.strip(), email=email, password_hash=hash_password(password), role="admin", last_login_at=utcnow())
        db.add(row)
        db.commit()
    audit.record(db, row.id, "auth.setup", "user", row.id, {"email": row.email}, request)
    _set_cookie(response, create_session(db, row.id))
    return _me(to_identity(row))


@router.post("/auth/login", response_model=CurrentUserOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> CurrentUserOut:
    email, ip = body.email.strip().lower(), _ip(request)
    if wait := throttle.wait_minutes(email, ip):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"Too many wrong passwords. Try again in {wait} min.")
    row = db.scalar(select(UserRow).where(UserRow.email == email))
    ok = verify_password(body.password, row.password_hash if row else _DUMMY_HASH)
    if not ok or row is None or not row.active:
        throttle.failed(email, ip)
        audit.record(db, row.id if row else "anonymous", "auth.login.failed", "user", row.id if row else None, {"email": email}, request)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password.")
    throttle.succeeded(email)
    row.last_login_at = utcnow()
    db.commit()
    audit.record(db, row.id, "auth.login", "user", row.id, request=request)
    _set_cookie(response, create_session(db, row.id))
    return _me(to_identity(row))


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> None:
    end_session(db, request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/api")


@router.put("/auth/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(body: PasswordIn, request: Request, response: Response, db: Session = Depends(get_db), user: User = Depends(signed_in_user)) -> None:
    row = db.get(UserRow, user.id)
    if row is None or not verify_password(body.current_password, row.password_hash):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Current password is wrong.")
    row.password_hash = hash_password(_password(body.new_password))
    db.commit()
    end_all_sessions(db, row.id)  # signs out other browsers too
    _set_cookie(response, create_session(db, row.id))
    audit.record(db, row.id, "auth.password.change", "user", row.id, request=request)


# ── Users (admins) ───────────────────────────────────────────────────────────
def _active_admins(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(UserRow).where(UserRow.role == "admin", UserRow.active.is_(True))) or 0


@router.get("/users", response_model=ListResponse[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(require_admin)) -> ListResponse[UserOut]:
    rows = db.scalars(select(UserRow).order_by(UserRow.created_at)).all()
    return ListResponse(items=[UserOut.model_validate(r) for r in rows], total=len(rows))


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserIn, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)) -> UserOut:
    email = _email(body.email)
    if db.scalar(select(UserRow).where(UserRow.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "A user with this email already exists.")
    row = UserRow(name=body.name.strip(), email=email, password_hash=hash_password(_password(body.password)), role=body.role)
    db.add(row)
    db.commit()
    audit.record(db, admin.id, "user.create", "user", row.id, {"email": email, "role": row.role}, request)
    return UserOut.model_validate(row)


@router.put("/users/{user_id}", response_model=UserOut)
def update_user(user_id: str, body: UserUpdateIn, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)) -> UserOut:
    row = db.get(UserRow, user_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    losing_admin = row.role == "admin" and row.active and ((body.role not in (None, "admin")) or body.active is False)
    if losing_admin and _active_admins(db) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "Keep at least one active admin.")
    changed: dict = {}
    if body.name is not None:
        row.name = body.name.strip()
        changed["name"] = True
    if body.role is not None and body.role != row.role:
        changed["role"] = body.role
        row.role = body.role
    if body.active is not None and body.active != row.active:
        changed["active"] = body.active
        row.active = body.active
    if body.password is not None:
        row.password_hash = hash_password(_password(body.password))
        changed["password"] = True  # that it changed, never the value
    db.commit()
    if changed.get("active") is False or changed.get("password"):
        end_all_sessions(db, row.id)
    audit.record(db, admin.id, "user.update", "user", row.id, changed, request)
    return UserOut.model_validate(row)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(user_id: str, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)) -> None:
    row = db.get(UserRow, user_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    if row.id == admin.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "You can't delete your own account.")
    if row.role == "admin" and row.active and _active_admins(db) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "Keep at least one active admin.")
    end_all_sessions(db, row.id)
    db.delete(row)
    db.commit()
    audit.record(db, admin.id, "user.delete", "user", user_id, {"email": row.email}, request)
