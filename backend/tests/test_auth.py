"""Sign-in, sessions and roles."""

from fastapi.testclient import TestClient

from app.main import app
from app.security import COOKIE, throttle

from .conftest import ADMIN, HEADERS, SAMPLE_APP, make_zip, signed_in, wait_ready


def _fresh() -> TestClient:
    c = TestClient(app)
    c.headers.update(HEADERS)
    return c


def test_everything_needs_sign_in(app_client):
    c = _fresh()
    for path in ("/api/v1/products", "/api/v1/me", "/api/v1/assessments", "/api/v1/settings/config", "/api/v1/users"):
        assert c.get(path).status_code == 401, path
    assert c.get("/api/v1/auth/status").json() == {"setupNeeded": False, "user": None, "ssoEnabled": False}


def test_setup_only_once(app_client):
    r = _fresh().post("/api/v1/auth/setup", json={"name": "X", "email": "x@example.com", "password": "another-pass-1"})
    assert r.status_code == 409


def test_login_logout_and_cookie(app_client):
    c = _fresh()
    r = c.post("/api/v1/auth/login", json={"email": ADMIN["email"].upper(), "password": ADMIN["password"]})  # email case doesn't matter
    assert r.status_code == 200 and r.json()["roles"] == ["admin"]
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/api" in cookie
    assert c.get("/api/v1/auth/status").json()["user"]["email"] == ADMIN["email"]
    token = c.cookies.get(COOKIE)

    from app.db import SessionLocal
    from app.models import AuditLog, UserSession

    with SessionLocal() as db:  # only a hash of the token is stored; passwords never reach the audit log
        assert db.query(UserSession).filter(UserSession.token_hash == token).count() == 0
        assert not any(ADMIN["password"] in str(a.detail) for a in db.query(AuditLog).all())

    assert c.post("/api/v1/auth/logout").status_code == 204
    c.cookies.set(COOKIE, token)  # the old token no longer works
    assert c.get("/api/v1/products").status_code == 401


def test_wrong_password_and_lockout(app_client):
    c = _fresh()
    throttle.reset()
    for _ in range(5):
        r = c.post("/api/v1/auth/login", json={"email": ADMIN["email"], "password": "wrong-password"})
        assert r.status_code == 401 and r.json()["detail"] == "Wrong email or password."
    r = c.post("/api/v1/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]})
    assert r.status_code == 429 and "Try again in" in r.json()["detail"]  # even the right password waits
    unknown = c.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "whatever-123"})
    assert unknown.status_code == 401 and unknown.json()["detail"] == "Wrong email or password."  # same answer
    throttle.reset()


def test_roles(client):
    viewer, tester = signed_in(client, "viewer"), signed_in(client, "tester")
    files = {"file": ("a.zip", make_zip(SAMPLE_APP), "application/zip")}
    data = {"name": "shared", "checks": "api", "ownerEmail": "o@example.com"}

    # Testers add products; everyone sees them (one shared workspace).
    r = tester.post("/api/v1/products/zip", files=files, data=data)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    for c in (client, viewer, tester):
        assert c.get(f"/api/v1/products/{pid}").status_code == 200
        assert pid in [p["id"] for p in c.get("/api/v1/products").json()["items"]]

    # Viewers can only read.
    assert viewer.post("/api/v1/products/zip", files={"file": ("a.zip", make_zip(SAMPLE_APP), "application/zip")}, data=data).status_code == 403
    assert viewer.put(f"/api/v1/products/{pid}/settings", json={"scope": "app", "name": "K", "value": "v"}).status_code == 403
    assert viewer.delete(f"/api/v1/products/{pid}").status_code == 403
    assert viewer.post("/api/v1/auth/logout").status_code == 204  # but may sign out

    # Only admins manage users.
    assert tester.get("/api/v1/users").status_code == 403
    assert tester.post("/api/v1/users", json={"name": "x", "email": "x2@example.com", "role": "admin", "password": "long-enough-1"}).status_code == 403
    wait_ready(tester, pid)
    assert tester.delete(f"/api/v1/products/{pid}").status_code == 204


def test_user_management_rules(client):
    url = "/api/v1/users"
    assert client.post(url, json={"name": "a", "email": "short@example.com", "role": "tester", "password": "short"}).status_code == 422
    assert client.post(url, json={"name": "a", "email": "not-an-email", "role": "tester", "password": "long-enough-1"}).status_code == 422
    assert client.post(url, json={"name": "a", "email": ADMIN["email"], "role": "tester", "password": "long-enough-1"}).status_code == 409

    me = client.get("/api/v1/me").json()["id"]
    assert client.delete(f"{url}/{me}").status_code == 409  # not yourself
    # The last-admin rule needs this to be the only active admin. Other tests in the session may have
    # added admins: switch them off for this check and back on after, or the PUT would really demote us
    # and every later test would run as a viewer.
    others = [u["id"] for u in client.get(url).json()["items"] if u["role"] == "admin" and u["active"] and u["id"] != me]
    for uid in others:
        assert client.put(f"{url}/{uid}", json={"active": False}).status_code == 200
    try:
        assert client.put(f"{url}/{me}", json={"role": "viewer"}).json()["detail"] == "Keep at least one active admin."
        assert client.put(f"{url}/{me}", json={"active": False}).status_code == 409
    finally:
        for uid in others:
            client.put(f"{url}/{uid}", json={"active": True})

    # Deactivating, or setting a new password, signs the user out everywhere.
    user = signed_in(client, "tester")
    assert user.get("/api/v1/products").status_code == 200
    assert client.put(f"{url}/{user.user_id}", json={"active": False}).json()["active"] is False
    assert user.get("/api/v1/products").status_code == 401
    assert _fresh().post("/api/v1/auth/login", json={"email": client.get(url).json()["items"][-1]["email"], "password": "user-password-1"}).status_code == 401

    other = signed_in(client, "viewer")
    client.put(f"{url}/{other.user_id}", json={"password": "brand-new-pass-1"})
    assert other.get("/api/v1/products").status_code == 401
    assert client.delete(f"{url}/{other.user_id}").status_code == 204
    assert client.delete(f"{url}/{other.user_id}").status_code == 404


def test_change_own_password(client):
    user = signed_in(client, "viewer")
    elsewhere = _fresh()
    email = next(u["email"] for u in client.get("/api/v1/users").json()["items"] if u["id"] == user.user_id)
    elsewhere.post("/api/v1/auth/login", json={"email": email, "password": "user-password-1"})

    assert user.put("/api/v1/auth/password", json={"currentPassword": "nope", "newPassword": "new-password-12"}).status_code == 422
    assert user.put("/api/v1/auth/password", json={"currentPassword": "user-password-1", "newPassword": "short"}).status_code == 422
    assert user.put("/api/v1/auth/password", json={"currentPassword": "user-password-1", "newPassword": "new-password-12"}).status_code == 204
    assert user.get("/api/v1/products").status_code == 200  # this browser stays signed in
    assert elsewhere.get("/api/v1/products").status_code == 401  # others are signed out
    assert _fresh().post("/api/v1/auth/login", json={"email": email, "password": "new-password-12"}).status_code == 200
