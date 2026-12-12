"""Build first, then test: nothing is tested until the app has built."""

from unittest.mock import MagicMock

from app.config import settings
from app.db import SessionLocal
from app.models import Product, Sandbox

from .conftest import SAMPLE_APP, make_zip, mark_built, wait_ready
from .test_source_check import _apk_bytes


def _upload(client, data: bytes, filename: str) -> dict:
    r = client.post(
        "/api/v1/products/zip",
        files={"file": (filename, data, "application/zip")},
        data={"name": "BF", "environment": "development", "riskTier": "tier_3", "checks": "security,ui", "ownerEmail": "o@example.com"},
    )
    assert r.status_code == 201, r.text
    return wait_ready(client, r.json()["id"])


def _caps(client, pid: str) -> dict[str, dict]:
    return {c["key"]: c for c in client.get(f"/api/v1/products/{pid}").json()["capabilities"]}


def _set_sandbox(pid: str, status: str) -> None:
    with SessionLocal() as db:
        sb = db.get(Sandbox, pid) or Sandbox(product_id=pid)
        sb.status, sb.url = status, "http://127.0.0.1:9" if status == "running" else None
        db.add(sb)
        db.commit()


def test_every_check_waits_for_the_build_and_the_reason_says_where_it_stands(client):
    pid = _upload(client, make_zip(SAMPLE_APP), "web.zip")["id"]
    def waiting(field):
        return {c[field] for k, c in _caps(client, pid).items() if k != "security"}  # security reads the source

    assert waiting("status") == {"needs-build"} and _caps(client, pid)["security"]["status"] == "ready"

    _set_sandbox(pid, "building")
    assert waiting("reason") == {"Building the app…"}
    _set_sandbox(pid, "failed")
    assert waiting("reason") == {"The build failed: fix it, then build again"}
    _set_sandbox(pid, "stopped")  # built before, but no longer running: it has to be built and started again
    assert _caps(client, pid)["ui"]["status"] == "needs-build"

    mark_built(pid)
    assert _caps(client, pid)["ui"]["status"] != "needs-build"


def test_a_run_is_refused_until_the_build_has_finished(client):
    pid = _upload(client, make_zip(SAMPLE_APP), "web.zip")["id"]
    refused = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "deployment", "options": {}})
    assert refused.status_code == 409 and refused.json()["detail"] == "Build the app first"


def test_nothing_waits_for_a_build_when_there_is_nothing_to_build(client):
    # An uploaded .apk is already built; a live URL the owner authorised is already running.
    apk = _upload(client, _apk_bytes(), "app.apk")
    assert all(c["status"] != "needs-build" for c in apk["capabilities"])

    pid = _upload(client, make_zip(SAMPLE_APP), "live.zip")["id"]
    client.put(f"/api/v1/products/{pid}/target", json={"url": "http://localhost:3000", "environment": "staging", "authorized": True})
    assert all(c["status"] != "needs-build" for c in _caps(client, pid).values())


def test_the_checks_start_after_the_build_not_with_the_upload(client, monkeypatch):
    from app.products import service as products
    from app.sandbox import service as sandbox

    started = MagicMock()
    monkeypatch.setattr(products, "start_checks", started)
    monkeypatch.setattr(settings, "sandbox_autostart", True)
    monkeypatch.setattr(sandbox.docker, "status", lambda: (True, "Docker test"))
    monkeypatch.setattr(sandbox, "start", lambda db, product, user_id: _set_sandbox(product.id, "building"))
    pid = _upload(client, make_zip(SAMPLE_APP), "web.zip")["id"]

    with SessionLocal() as db:
        product = db.get(Product, pid)
        products._autostart(db, product, product.owner_id)
        started.assert_not_called()  # the app is still building: nothing is tested
        assert (product.discovery or {}).get("checksPending") is True

        _set_sandbox(pid, "running")
        db.refresh(product)
        assert products.start_checks_after_build(db, product, product.owner_id) is True
        started.assert_called_once()
        assert "checksPending" not in (product.discovery or {})
        assert products.start_checks_after_build(db, product, product.owner_id) is False  # only once


def test_a_failed_build_never_starts_the_checks(client, monkeypatch):
    from app.products import service as products
    from app.sandbox import service as sandbox

    started = MagicMock()
    monkeypatch.setattr(products, "start_checks", started)
    monkeypatch.setattr(settings, "sandbox_autostart", True)
    monkeypatch.setattr(sandbox.docker, "status", lambda: (True, "Docker test"))
    monkeypatch.setattr(sandbox, "start", lambda db, product, user_id: _set_sandbox(product.id, "failed"))
    pid = _upload(client, make_zip(SAMPLE_APP), "web.zip")["id"]
    with SessionLocal() as db:
        product = db.get(Product, pid)
        products._autostart(db, product, product.owner_id)
    started.assert_not_called()


def test_the_assistant_is_told_the_real_build_state(client):
    pid = _upload(client, make_zip(SAMPLE_APP), "web.zip")["id"]

    def build():
        body = client.get("/api/v1/assistant/context", params={"product_id": pid}).json()
        return (body.get("product") or body.get("summary", {}).get("product"))["build"]

    waiting = build()
    assert waiting["state"] == "waiting" and waiting["reason"] == "Build the app first"
    _set_sandbox(pid, "building")
    assert build()["state"] == "building"
    mark_built(pid)
    assert build()["state"] == "built" and build()["reason"] is None
