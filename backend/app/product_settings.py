"""Per-product settings: app environment variables, test request headers, and the test login.

Values are always encrypted at rest. Secret values are never returned by the API (only a hint),
are passed only to that product's sandbox or tests, and are redacted from logs and evidence.
"""

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Product, ProductSetting
from .security import decrypt, encrypt, mask_secret

ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")
HEADER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,99}$")
MAX_VALUE = 4000
MAX_PER_PRODUCT = 100

# Set by AgnoGuard itself, or would break the container or the host.
RESERVED_ENV = {"PATH", "HOME", "HOSTNAME", "PORT", "HOST", "PYTHONPATH", "LD_PRELOAD", "LD_LIBRARY_PATH", "NODE_OPTIONS"}
# Headers the HTTP client must control.
RESERVED_HEADERS = {"host", "content-length", "transfer-encoding", "connection", "upgrade"}


# The test login (scope "login"): the account the UI tests sign in with. Fixed names only.
LOGIN_FIELDS: dict[str, str] = {
    "username": "Username or email of a test account",
    "password": "Its password (always stored as a secret)",
    "login_path": "Web: the login page, e.g. /login (default: the start page)",
    "username_field": "Optional: CSS selector (web) or text/id (mobile) of the username field",
    "password_field": "Optional: CSS selector (web) or text/id (mobile) of the password field",
    "submit_button": "Optional: CSS selector (web) or text (mobile) of the sign-in button",
    "success_text": "Optional: text that is visible only after signing in, e.g. Log out",
}


class SettingError(ValueError):
    pass


def validate(scope: str, name: str, value: str) -> str:
    name = name.strip()
    if scope == "app":
        if not ENV_NAME.match(name):
            raise SettingError("Use letters, digits and _ (e.g. GEMINI_API_KEY).")
        if name.upper() in RESERVED_ENV:
            raise SettingError(f"{name} is set by AgnoGuard and can't be changed.")
    elif scope == "test":
        if not HEADER_NAME.match(name):
            raise SettingError("Use a header name like Authorization or X-Api-Key.")
        if name.lower() in RESERVED_HEADERS:
            raise SettingError(f"The {name} header can't be set.")
    elif scope == "login":
        if name not in LOGIN_FIELDS:
            raise SettingError(f"Use one of: {', '.join(LOGIN_FIELDS)}.")
        if "${" in value and name not in ("username", "password"):  # Maestro evaluates ${...} as code
            raise SettingError("A ${ ... } expression can't be used here.")
        if name == "login_path" and (not value.startswith("/") or value.startswith("//")):
            raise SettingError("The login page must be a path on the app, like /login.")
    else:
        raise SettingError("Unknown scope.")
    if len(value) > MAX_VALUE:
        raise SettingError(f"Value is too long (max {MAX_VALUE} characters).")
    if "\n" in value or "\r" in value or "\x00" in value:
        raise SettingError("Value must be a single line.")
    return name


def rows_for(db: Session, product_ids: list[str], scope: str) -> list[ProductSetting]:
    """One scope of settings for many products at once."""
    return list(db.scalars(select(ProductSetting).where(ProductSetting.product_id.in_(product_ids), ProductSetting.scope == scope)))


def rows(db: Session, product_id: str, scope: str | None = None) -> list[ProductSetting]:
    if scope == "login" and (cached := db.info.get("bulk")) and product_id in cached["product_ids"]:
        return sorted(cached["login"].get(product_id, []), key=lambda r: (r.scope, r.name))
    q = select(ProductSetting).where(ProductSetting.product_id == product_id)
    if scope:
        q = q.where(ProductSetting.scope == scope)
    return list(db.scalars(q.order_by(ProductSetting.scope, ProductSetting.name)))


def put(db: Session, product: Product, scope: str, name: str, value: str, secret: bool) -> ProductSetting:
    name = validate(scope, name, value)
    if scope == "login" and name == "password":
        secret = True
    row = db.get(ProductSetting, (product.id, scope, name))
    if row is None:
        if len(rows(db, product.id)) >= MAX_PER_PRODUCT:
            raise SettingError(f"At most {MAX_PER_PRODUCT} settings per product.")
        row = ProductSetting(product_id=product.id, scope=scope, name=name, value=encrypt(value), secret=secret)
        db.add(row)
    else:
        row.value, row.secret = encrypt(value), secret
    db.commit()
    return row


def delete(db: Session, product_id: str, scope: str, name: str) -> bool:
    row = db.get(ProductSetting, (product_id, scope, name))
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True


def values(db: Session, product_id: str, scope: str) -> dict[str, str]:
    """Decrypted values, for the sandbox (app) or the test tools (test). Never returned by the API."""
    out = {}
    for r in rows(db, product_id, scope):
        v = decrypt(r.value)
        if v is not None:
            out[r.name] = v
    return out


def secret_values(db: Session, product_id: str) -> list[str]:
    """Every secret value of a product, to redact from logs and evidence."""
    out = []
    for r in rows(db, product_id):
        if r.secret and (v := decrypt(r.value)) and len(v) >= 4:
            out.append(v)
    return out


def describe(r: ProductSetting) -> dict[str, Any]:
    v = decrypt(r.value) or ""
    return {
        "scope": r.scope,
        "name": r.name,
        "secret": r.secret,
        "value": None if r.secret else v,
        "hint": mask_secret(v) if r.secret and v else None,
        "updated_at": r.updated_at,
    }


def redact_known(text: str, secrets: list[str]) -> str:
    for s in sorted(secrets, key=len, reverse=True):
        text = text.replace(s, "[REDACTED]")
    return text


def login_config(db: Session, product_id: str) -> dict[str, str] | None:
    """The test login, or None unless both a username and a password are set."""
    v = values(db, product_id, "login")
    if not v.get("username") or not v.get("password"):
        return None
    return {k: v[k] for k in LOGIN_FIELDS if v.get(k)}
