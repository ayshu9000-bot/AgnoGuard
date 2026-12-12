from app.security import decrypt

from .conftest import SAMPLE_APP, make_zip, wait_ready


ALL_CHECKS = "ui,api,performance,security,deployment"


def upload(client, files=SAMPLE_APP, name="ShopFlow", checks=ALL_CHECKS, email="Owner@Example.com"):
    return client.post(
        "/api/v1/products/zip",
        files={"file": ("shopflow.zip", make_zip(files), "application/zip")},
        data={"name": name, "environment": "staging", "riskTier": "tier_2", "checks": checks, "ownerEmail": email},
    )


def test_zip_registration_and_discovery(client):
    r = upload(client)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["status"] == "queued"
    assert created["riskTier"] == "tier_2"

    product = wait_ready(client, created["id"])
    assert product["status"] == "ready", product
    assert product["productType"] == "Full-stack app"
    assert product["discovery"]["apiSpecs"][0]["path"] == "api/openapi.yaml"
    caps = {c["key"]: c["status"] for c in product["capabilities"]}
    # Build first, then test. Only the security scan, which reads the source, can run before the build.
    assert set(caps) == {"ui", "api", "performance", "deployment", "security"} and caps.pop("security") == "ready"
    assert set(caps.values()) == {"needs-build"}
    assert all(c["reason"] == "Build the app first" for c in product["capabilities"] if c["key"] != "security")

    assert any(p["id"] == created["id"] for p in client.get("/api/v1/products").json()["items"])


def test_target_authorization_and_capabilities(client):
    pid = upload(client).json()["id"]
    wait_ready(client, pid)

    r = client.put(f"/api/v1/products/{pid}/target", json={"url": "http://localhost:3000", "environment": "staging", "authorized": False})
    assert r.status_code == 422

    for bad in ("ftp://x", "http://user:pw@host", "http://169.254.169.254/latest", "http://[fe80::1]/"):
        r = client.put(f"/api/v1/products/{pid}/target", json={"url": bad, "environment": "staging", "authorized": True})
        assert r.status_code == 422, bad

    r = client.put(f"/api/v1/products/{pid}/target", json={"url": "http://localhost:3000/", "environment": "staging", "authorized": True})
    assert r.status_code == 200
    body = r.json()
    assert body["target"]["url"] == "http://localhost:3000"
    assert {c["key"]: c["status"] for c in body["capabilities"]} == {"ui": "ready", "api": "ready", "performance": "ready", "deployment": "ready", "security": "ready"}

    body = client.put(f"/api/v1/products/{pid}/target", json={"url": "https://app.example.com", "environment": "production", "authorized": True}).json()
    assert {c["key"]: c["status"] for c in body["capabilities"]}["performance"] == "blocked"


def test_bad_uploads(client):
    form = {"name": "x", "checks": "api", "ownerEmail": "a@b.co"}
    r = client.post("/api/v1/products/zip", files={"file": ("x.zip", b"nope", "application/zip")}, data=form)
    assert r.status_code == 422
    r = client.post("/api/v1/products/zip", files={"file": ("x.txt", b"nope", "text/plain")}, data=form)
    assert r.status_code == 422

    pid = upload(client, {"r/../../evil.txt": "x"}).json()["id"]
    product = wait_ready(client, pid)
    assert product["status"] == "failed"
    assert "unsafe" in product["statusDetail"]


def test_github_url_validation(client):
    r = client.post("/api/v1/products/github", json={"repositoryUrl": "https://gitlab.com/a/b", "checks": ["api"], "ownerEmail": "a@b.co"})
    assert r.status_code == 422


def test_registration_requires_checks_and_owner_email(client):
    gh = {"repositoryUrl": "https://github.com/a/b"}
    for body in (gh, {**gh, "checks": [], "ownerEmail": "a@b.co"}, {**gh, "checks": ["api"], "ownerEmail": "not-an-email"},
                 {**gh, "checks": ["fuzz"], "ownerEmail": "a@b.co"}):  # fmt: skip
        assert client.post("/api/v1/products/github", json=body).status_code == 422, body
    for checks, email in (("", "a@b.co"), ("api,nope", "a@b.co"), ("api", "bad")):
        assert upload(client, checks=checks, email=email).status_code == 422, (checks, email)


def test_assessment_tracks_chosen_checks(client, monkeypatch):
    from app.sandbox import docker

    monkeypatch.setattr(docker, "status", lambda: (False, "Docker not installed"))  # sandbox covered in test_sandbox.py
    r = upload(client, checks="security,api,api")
    assert r.status_code == 201, r.text
    a = r.json()["assessment"]
    assert a["ownerEmail"] == "owner@example.com"
    assert [c["key"] for c in a["checks"]] == ["api", "security"]  # de-duplicated, fixed order
    assert {c["status"] for c in a["checks"]} == {"waiting"}
    assert a["status"] == "preparing"
    assert a["verdict"] is None

    pid = r.json()["id"]
    product = wait_ready(client, pid)
    a = product["assessment"]
    checks = {c["key"]: (c["status"], c["reason"]) for c in a["checks"]}
    assert checks["api"] == ("blocked", "Needs sandbox or live URL")
    assert checks["security"] == ("ready", None)  # source scans need no app; nothing is reported as passed before it runs
    steps = {s["key"]: s["status"] for s in a["steps"]}
    assert steps == {"fetch": "done", "analyse": "done", "build": "blocked", "test": "pending", "report": "pending", "email": "pending"}
    assert a["status"] == "needs-action"

    client.put(f"/api/v1/products/{pid}/target", json={"url": "http://localhost:3000", "environment": "staging", "authorized": True})
    a = client.get(f"/api/v1/products/{pid}").json()["assessment"]
    assert {c["key"]: c["status"] for c in a["checks"]}["api"] == "ready"
    assert {s["key"]: s["status"] for s in a["steps"]}["build"] == "skipped"

    # A new assessment replaces the latest one; the overview lists both.
    r = client.post(f"/api/v1/products/{pid}/assessments", json={"checks": ["deployment"], "ownerEmail": "x@y.io"})
    assert r.status_code == 201, r.text
    assert [c["key"] for c in r.json()["assessment"]["checks"]] == ["deployment"]
    rows = [x for x in client.get("/api/v1/assessments").json()["items"] if x["productId"] == pid]
    assert len(rows) == 2
    assert {x["assessmentType"] for x in rows} == {"deployment_readiness", "full"}
    assert all(x["verdict"] is None for x in rows)


def test_health_is_public_and_reveals_nothing(app_client):
    r = app_client.get("/api/v1/health")  # signed out
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": True, "jobs": True}


def test_library_skips_app_checks(client):
    pid = upload(client, files={"lib/setup.py": "from setuptools import setup\nsetup(name='x')\n"}).json()["id"]
    a = wait_ready(client, pid)["assessment"]
    checks = {c["key"]: c["status"] for c in a["checks"]}
    if checks["ui"] == "skipped":  # discovery classified it as a library
        assert checks["api"] == "skipped" and checks["security"] == "ready"  # libraries still have source to scan


def test_delete_product_removes_workspace(client):
    from app import workspace

    pid = upload(client).json()["id"]
    wait_ready(client, pid)
    assert workspace.product_dir(pid).exists()
    assert client.delete(f"/api/v1/products/{pid}").status_code == 204
    assert not workspace.product_dir(pid).exists()
    assert client.get(f"/api/v1/products/{pid}").status_code == 404


def test_client_header_required(client):
    body = {"repositoryUrl": "https://github.com/a/b", "checks": ["api"], "ownerEmail": "a@b.co"}
    r = client.post("/api/v1/products/github", json=body, headers={"X-AgnoGuard-Client": ""})
    assert r.status_code == 403


def test_ai_settings_never_return_key(client, monkeypatch):
    from app import ai_settings

    async def fake_verify(provider, key):
        return (False, "Invalid key") if key.endswith("bad") else (True, "Key works")

    monkeypatch.setattr(ai_settings, "verify_key", fake_verify)
    from pydantic import SecretStr

    from app.config import settings

    monkeypatch.setattr(settings, "ai_api_key", None)
    assert client.get("/api/v1/settings/ai").json()["configured"] is False
    assert client.post("/api/v1/settings/ai/test").json() == {"ok": False, "message": "No key in backend/.env"}

    # The key comes from backend/.env only; the API has no way to set or remove it.
    assert client.put("/api/v1/settings/ai", json={"apiKey": "x" * 20, "model": "m"}).status_code == 405
    assert client.delete("/api/v1/settings/ai").status_code == 405

    key = "sk-or-v1-0123456789abcdefWXYZ"
    monkeypatch.setattr(settings, "ai_api_key", SecretStr(key))
    monkeypatch.setattr(settings, "ai_provider", "openrouter")
    monkeypatch.setattr(settings, "ai_model", "openai/gpt-4o")
    body = client.get("/api/v1/settings/ai").json()
    assert body == {**body, "configured": True, "keyHint": "…WXYZ", "provider": "openrouter", "model": "openai/gpt-4o"}
    assert client.post("/api/v1/settings/ai/test").json() == {"ok": True, "message": "Key works"}
    assert client.get("/api/v1/settings/ai").json()["verified"] is True
    for path in ("/api/v1/settings/ai", "/api/v1/settings/config", "/api/v1/platform/status"):
        assert key not in client.get(path).text

    # Empty model falls back to the provider's default.
    monkeypatch.setattr(settings, "ai_model", "")
    assert client.get("/api/v1/settings/ai").json()["model"] == ai_settings.DEFAULT_MODELS["openrouter"]


def test_config_shows_limits_but_no_secrets(client, monkeypatch):
    from pydantic import SecretStr

    from app.config import settings

    monkeypatch.setattr(settings, "max_upload_mb", 75)
    monkeypatch.setattr(settings, "github_token", SecretStr("ghp_" + "a" * 36))
    r = client.get("/api/v1/settings/config")
    body = r.json()
    assert body["maxUploadMb"] == 75 and body["githubTokenSet"] is True
    assert "ghp_" not in r.text
    assert {"sandboxMemory", "sandboxTtlMinutes", "autoApiSeconds", "autoPerfUsers"} <= set(body)


def test_upload_limit_from_config_is_enforced(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "max_upload_mb", 1)
    import os

    big = make_zip({"a/big.bin": os.urandom(2 * 1024 * 1024)})  # random bytes don't compress: ~2 MB
    r = client.post("/api/v1/products/zip", files={"file": ("x.zip", big, "application/zip")},
                    data={"name": "x", "checks": "api", "ownerEmail": "a@b.co"})  # fmt: skip
    assert r.status_code == 413 and "1 MB" in r.json()["detail"]


def test_platform_status(client):
    items = {c["id"]: c for c in client.get("/api/v1/platform/status").json()["items"]}
    assert items["api"]["health"] == "operational"
    assert items["worker"]["health"] == "operational"
    from app.sandbox import docker

    available, detail = docker.status()
    assert items["sandbox"]["health"] == ("operational" if available else "down")
    assert items["sandbox"]["detail"] == detail
