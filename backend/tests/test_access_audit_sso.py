"""Restricted products, live URL approval, the tamper-evident audit log and company sign-in."""

import json
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import delete, select, update

from app import audit
from app.api import assistant
from app.governance.release import finding_fingerprint
from app.security import end_all_sessions
from app.testing.adapters.base import same_origin_only
from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import AuditHead, AuditLog, User

from .conftest import HEADERS, signed_in
from .test_release_gate import _product, _run


# ── Restricted products ──────────────────────────────────────────────────────
def _restrict(client, product_id, members=()):
    response = client.put(f"/api/v1/products/{product_id}/access", json={"restricted": True, "memberIds": list(members)})
    assert response.status_code == 200, response.text


def test_a_restricted_product_is_invisible_to_non_members(client):
    product_id, assessment_id = _product(client)
    member, stranger = signed_in(client, "tester"), signed_in(client, "tester")
    run_id = _run(product_id, assessment_id, member.user_id, [("failed", "high")])
    _restrict(client, product_id, [member.user_id])

    paths = [
        f"/api/v1/products/{product_id}",
        f"/api/v1/products/{product_id}/test-runs",
        f"/api/v1/products/{product_id}/settings",
        f"/api/v1/test-runs/{run_id}",
        f"/api/v1/test-runs/{run_id}/artifacts/report.json",
        f"/api/v1/assessments/{assessment_id}/report",
        f"/api/v1/assessments/{assessment_id}/events",
        f"/api/v1/assessments/{assessment_id}/passport",
        f"/api/v1/release/assessments/{assessment_id}/gate",
        f"/api/v1/release/products/{product_id}/exceptions",
    ]
    for path in paths:
        assert stranger.get(path).status_code == 404, path
    assert stranger.post(f"/api/v1/products/{product_id}/sandbox").status_code == 404
    assert stranger.delete(f"/api/v1/products/{product_id}").status_code == 404

    for path in ("/api/v1/products", "/api/v1/assessments", "/api/v1/findings", "/api/v1/test-runs", "/api/v1/agent-runs", "/api/v1/agent-command-center/overview"):
        body = stranger.get(path)
        if body.status_code == 200:
            assert product_id not in body.text and run_id not in body.text and assessment_id not in body.text, path

    assert member.get(f"/api/v1/products/{product_id}").status_code == 200
    assert member.get(f"/api/v1/test-runs/{run_id}").status_code == 200
    assert product_id in member.get("/api/v1/findings").text
    assert client.get(f"/api/v1/products/{product_id}").json()["restricted"] is True


def test_only_admins_change_who_has_access(client):
    product_id, _ = _product(client)
    tester = signed_in(client, "tester")
    assert tester.put(f"/api/v1/products/{product_id}/access", json={"restricted": False}).status_code == 403
    assert client.put(f"/api/v1/products/{product_id}/access", json={"restricted": True, "memberIds": ["usr_nobody"]}).status_code == 422


def test_platform_logs_are_for_admins(client):
    tester = signed_in(client, "tester")
    for path in ("/api/v1/system/events/recent", "/api/v1/system/process-logs", "/api/v1/audit-logs"):
        assert tester.get(path).status_code == 403, path


# ── Live URL approval ────────────────────────────────────────────────────────
def test_a_testers_live_url_waits_for_an_admin(client):
    product_id, _ = _product(client)
    tester = signed_in(client, "tester")
    url = "http://internal.example:8000"
    body = tester.put(f"/api/v1/products/{product_id}/target", json={"url": url, "environment": "staging", "authorized": True}).json()
    assert body["target"] is None and body["pendingTarget"]["url"] == url
    # Not reachable from the Workbench, nor usable as a test target.
    assert tester.post("/api/v1/workbench/headers-audit", json={"url": url}).status_code == 403

    approve = f"/api/v1/products/{product_id}/target/approve"
    assert tester.post(approve, json={"url": url}).status_code == 403
    assert client.post(approve, json={"url": "http://other.example"}).status_code == 409
    body = client.post(approve, json={"url": url}).json()
    assert body["target"]["url"] == url and body["pendingTarget"] is None


# ── Audit chain ──────────────────────────────────────────────────────────────
@pytest.fixture
def clean_log():
    """The chain starts again, and is left clean for the next test."""

    def clear():
        with SessionLocal() as db:
            db.execute(delete(AuditLog))
            db.execute(delete(AuditHead))
            db.commit()

    clear()
    yield
    clear()


def _write(count=3):
    with SessionLocal() as db:
        for number in range(count):
            audit.record(db, "usr_a", f"test.step{number}", "thing", str(number), {"n": number, "pair": (1, 2)})


def _verify():
    with SessionLocal() as db:
        return audit.verify(db)


def test_an_untouched_log_verifies(client, clean_log):
    _write()
    result = _verify()
    assert result["intact"] and result["checked"] == 3 and result["unsigned"] == 0
    assert client.get("/api/v1/audit/verify").json()["intact"] is True


@pytest.mark.parametrize(
    "tamper",
    [
        lambda ids: update(AuditLog).where(AuditLog.id == ids[1]).values(actor="usr_someone_else"),
        lambda ids: update(AuditLog).where(AuditLog.id == ids[1]).values(detail={"n": 99}),
        lambda ids: delete(AuditLog).where(AuditLog.id == ids[1]),
        lambda ids: delete(AuditLog).where(AuditLog.id == ids[2]),
        lambda ids: update(AuditLog).where(AuditLog.id == ids[1]).values(entry_hash=None),
    ],
    ids=["actor", "detail", "removed", "truncated", "unchained"],
)
def test_tampering_is_detected(clean_log, tamper):
    _write()
    with SessionLocal() as db:
        ids = db.scalars(select(AuditLog.id).order_by(AuditLog.id)).all()
        db.execute(tamper(ids))
        db.commit()
    assert _verify()["intact"] is False


def test_the_chain_cannot_be_rebuilt_without_the_key(clean_log, monkeypatch):
    keys = settings.passport_signing_keys
    monkeypatch.setattr(settings, "passport_signing_keys", None)
    _write()  # what someone without the key could produce
    monkeypatch.setattr(settings, "passport_signing_keys", keys)
    assert _verify()["intact"] is False


def test_concurrent_writers_do_not_fork_the_chain(clean_log):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: _write(5), range(8)))
    result = _verify()
    assert result["intact"] and result["checked"] == 40, result


# ── Company sign-in ──────────────────────────────────────────────────────────
ISSUER = "https://id.example.com"


class FakeProvider:
    def __init__(self, monkeypatch):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.claims: dict = {}
        self.sign_with = self.key
        self.sent: dict = {}
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        documents = {
            f"{ISSUER}/.well-known/openid-configuration": {
                "issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize",
                "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/keys",
            },
            f"{ISSUER}/keys": {"keys": [{**jwk, "kid": "one"}]},
        }  # fmt: skip

        def get(url, **_):
            return httpx.Response(200, json=documents[url], request=httpx.Request("GET", url))

        def post(url, data, **_):
            self.sent = data
            token = jwt.encode(self.claims, self.sign_with, algorithm="RS256", headers={"kid": "one"})
            return httpx.Response(200, json={"id_token": token}, request=httpx.Request("POST", url))

        monkeypatch.setattr("app.sso.httpx.get", get)
        monkeypatch.setattr("app.sso.httpx.post", post)
        monkeypatch.setattr(settings, "oidc_issuer_url", ISSUER)
        monkeypatch.setattr(settings, "oidc_client_id", "agnoguard")
        monkeypatch.setattr(settings, "oidc_client_secret", SecretStr("s3cret"))
        monkeypatch.setattr(settings, "oidc_redirect_url", "http://testserver/api/v1/auth/oidc/callback")

    def sign_in(self, email: str, **claims):
        browser = TestClient(app, headers=HEADERS)
        start = browser.get("/api/v1/auth/oidc/login", follow_redirects=False)
        query = parse_qs(urlparse(start.headers["location"]).query)
        assert query["code_challenge_method"] == ["S256"]
        now = int(time.time())
        self.claims = {
            "iss": ISSUER, "aud": "agnoguard", "sub": email, "email": email, "email_verified": True,
            "iat": now, "exp": now + 300, "nonce": query["nonce"][0], **claims,
        }  # fmt: skip
        done = browser.get("/api/v1/auth/oidc/callback", params={"code": "c", "state": query["state"][0]}, follow_redirects=False)
        return browser, done


@pytest.fixture
def provider(client, monkeypatch):
    return FakeProvider(monkeypatch)


def _signed_in_email(browser) -> str | None:
    user = browser.get("/api/v1/auth/status").json()["user"]
    return user and user["email"]


def _existing(client) -> str:
    with SessionLocal() as db:
        return db.get(User, signed_in(client, "tester").user_id).email


def test_sso_signs_in_an_existing_user(client, provider):
    email = _existing(client)
    browser, done = provider.sign_in(email)
    assert done.status_code == 303 and done.headers["location"] == "/"
    assert _signed_in_email(browser) == email
    assert provider.sent["code_verifier"]
    assert browser.get("/api/v1/auth/status").json()["ssoEnabled"] is True


@pytest.mark.parametrize(
    "claims",
    [{"email_verified": False}, {"aud": "another-app"}, {"iss": "https://evil.example"}, {"nonce": "replayed"}, {"exp": 1}],
)
def test_sso_refuses_a_bad_token(client, provider, claims):
    browser, done = provider.sign_in(_existing(client), **claims)
    assert "ssoError" in done.headers["location"] and _signed_in_email(browser) is None


def test_sso_refuses_a_token_signed_by_someone_else(client, provider):
    provider.sign_with = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    browser, done = provider.sign_in(_existing(client))
    assert "ssoError" in done.headers["location"] and _signed_in_email(browser) is None


def test_sso_does_not_create_accounts_unless_told_to(client, provider, monkeypatch):
    browser, _ = provider.sign_in("newcomer@example.com")
    assert _signed_in_email(browser) is None
    monkeypatch.setattr(settings, "oidc_auto_create", True)
    browser, _ = provider.sign_in("newcomer@example.com")
    assert browser.get("/api/v1/auth/status").json()["user"]["roles"] == ["viewer"]


def test_sso_callback_needs_the_browser_that_started_it(client, provider):
    done = TestClient(app, headers=HEADERS).get("/api/v1/auth/oidc/callback", params={"code": "c", "state": "forged"}, follow_redirects=False)
    assert "ssoError" in done.headers["location"]


# ── Found by the security review ─────────────────────────────────────────────
def test_a_narrowed_scan_does_not_count(client):
    product_id, assessment_id = _product(client)
    _run(product_id, assessment_id, "usr_x", [("failed", "critical")])
    _run(product_id, assessment_id, "usr_x", [("passed", None)], options={"secrets": False, "code": False}, created_at=datetime.now(UTC) + timedelta(seconds=5))
    body = client.get(f"/api/v1/release/assessments/{assessment_id}/gate").json()
    assert body["verdict"] != "pass", body["reasons"]


def test_an_exception_covers_one_place_only():
    first = finding_fingerprint("prd_a", "security", "rule", "Secret", "app/a.py:3")
    assert first != finding_fingerprint("prd_a", "security", "rule", "Secret", "app/b.py:9")


@pytest.mark.parametrize("path", ["http://attacker.example/x", "@attacker.example/x", "//attacker.example/x"])
def test_test_requests_cannot_leave_the_target(path):
    base = "http://target.example:8000"
    sent = []
    transport = httpx.MockTransport(lambda request: sent.append(str(request.url.host)) or httpx.Response(200))
    with httpx.Client(transport=transport, event_hooks=same_origin_only(base)) as http:
        url = base + path if not path.startswith("http") else path
        try:
            http.get(url)
        except (httpx.HTTPError, httpx.InvalidURL):
            pass
    assert "attacker.example" not in sent


def test_a_new_password_revokes_ci_tokens(client):
    tester = signed_in(client, "tester")
    token = tester.post("/api/v1/release/tokens", json={"name": "ci"}).json()["token"]
    with SessionLocal() as db:
        end_all_sessions(db, tester.user_id)
    _, assessment_id = _product(client)
    anonymous = TestClient(app, headers={**HEADERS, "Authorization": f"Bearer {token}"})
    assert anonymous.get(f"/api/v1/release/assessments/{assessment_id}/gate").status_code == 401


def test_assistant_shows_no_log_lines_without_a_product(tmp_path, monkeypatch):
    (tmp_path / "backend.log").write_text("ERROR prd_secret failed\n")
    monkeypatch.setattr(assistant, "BACKEND_DIR", tmp_path)
    assert assistant._tail_backend_log(scope_ids=[]) == ""


def test_a_log_with_its_protection_stripped_is_not_intact(clean_log):
    _write()
    with SessionLocal() as db:
        db.execute(update(AuditLog).values(entry_hash=None))
        db.execute(delete(AuditHead))
        db.commit()
    assert _verify()["intact"] is False
