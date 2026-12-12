"""The UI check must be able to run when the person asks for it: the app is not stopped under it, a stopped
app is explained and can be started, and a fix on disk is never silently ignored by the running backend."""

from datetime import UTC, datetime, timedelta

from app import guidance, runtime
from app.db import SessionLocal
from app.models import Product, Sandbox, TestRun
from app.sandbox import service as sandbox_service

from .conftest import make_zip, mark_built, wait_ready

APP = {"svc/requirements.txt": "fastapi\n", "svc/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"}


def _product(client, name):
    r = client.post("/api/v1/products/zip", files={"file": ("svc.zip", make_zip(APP), "application/zip")}, data={"name": name, "checks": "ui", "ownerEmail": "o@example.com"})
    pid = r.json()["id"]
    wait_ready(client, pid)
    mark_built(pid)
    with SessionLocal() as db:
        product = db.get(Product, pid)
        product.discovery = {**(product.discovery or {}), "applicationType": "web-app"}  # a site with a UI, so the UI check applies
        db.commit()
    return pid


def _expire(pid):
    with SessionLocal() as db:
        db.get(Sandbox, pid).expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()


def test_an_app_is_not_stopped_while_a_check_is_using_it(client, monkeypatch):
    pid = _product(client, "timer-in-use")
    stopped = []
    monkeypatch.setattr(sandbox_service, "stop", lambda db, product, detail="": stopped.append(product.id))
    with SessionLocal() as db:
        run = TestRun(product_id=pid, capability="ui", status="running", target_url="http://127.0.0.1:9", options={}, owner_id="u")
        db.add(run)
        db.commit()
        run_id = run.id
    _expire(pid)
    sandbox_service._expire_once()
    assert pid not in stopped  # a check is running: more time, not a stop
    with SessionLocal() as db:
        assert db.get(Sandbox, pid).expires_at.replace(tzinfo=UTC) > datetime.now(UTC)
        db.get(TestRun, run_id).status = "completed"  # idle now
        db.commit()
    _expire(pid)
    sandbox_service._expire_once()
    assert pid in stopped  # nothing uses it: the timer still saves memory
    client.delete(f"/api/v1/products/{pid}")


def test_waiting_for_the_owner_also_keeps_the_app_open(client, monkeypatch):
    pid = _product(client, "timer-waiting")
    stopped = []
    monkeypatch.setattr(sandbox_service, "stop", lambda db, product, detail="": stopped.append(product.id))
    with SessionLocal() as db:
        db.add(TestRun(product_id=pid, capability="ui", status="needs-input", target_url="http://127.0.0.1:9", options={}, owner_id="u"))
        db.commit()
    _expire(pid)
    sandbox_service._expire_once()
    assert pid not in stopped  # the saved check continues in the same app when the owner answers
    client.delete(f"/api/v1/products/{pid}")


def test_starting_or_finishing_a_check_restarts_the_timer(client):
    pid = _product(client, "timer-touch")
    _expire(pid)
    with SessionLocal() as db:
        sandbox_service.touch(db, pid)
        assert db.get(Sandbox, pid).expires_at.replace(tzinfo=UTC) > datetime.now(UTC) + timedelta(minutes=5)
    client.delete(f"/api/v1/products/{pid}")


def test_a_stopped_app_is_explained_and_can_be_started_from_the_page(client, monkeypatch):
    from app.sandbox import docker

    monkeypatch.setattr(docker, "status", lambda: (True, ""))  # the advice differs when Docker is down
    pid = _product(client, "timer-explained")
    with SessionLocal() as db:
        sb = db.get(Sandbox, pid)
        sb.status, sb.url, sb.detail = "stopped", None, "Stopped after time limit"
        db.commit()
    body = client.get(f"/api/v1/products/{pid}").json()["assessment"]
    ui = next(c for c in body["checks"] if c["key"] == "ui")
    g = ui["guidance"]
    assert g["code"] == "app-stopped-timer" and g["action"]["kind"] == "start-app"
    assert "not broken" in g["why"] and "Press Start" in g["fix"]
    build = next(r for r in body["readiness"] if r["key"] == "build")
    assert build["state"] == "pending" and build["action"]["kind"] == "sandbox"
    client.delete(f"/api/v1/products/{pid}")


def test_guidance_for_an_app_that_never_answered_offers_to_start_it():
    g = guidance.explain("ui", "blocked", "Needs sandbox or live URL")
    assert g["code"] == "needs-app" and g["action"]["kind"] == "start-app"
    assert guidance.explain("ui", "blocked", None, TestRun(product_id="p", capability="ui", status="blocked", status_detail="Target unreachable", target_url="x", options={}, owner_id="u"))["action"]["kind"] == "start-app"


def test_the_screen_is_told_when_the_code_on_disk_is_newer_than_the_running_backend(client, monkeypatch):
    assert set(client.get("/api/v1/runtime").json()) == {"startedAt", "restartNeeded"}
    monkeypatch.setattr(runtime, "newest_change", lambda: runtime.STARTED + 600)  # a fix was saved ten minutes after start
    assert client.get("/api/v1/runtime").json()["restartNeeded"] is True
    monkeypatch.setattr(runtime, "newest_change", lambda: runtime.STARTED - 5)
    assert client.get("/api/v1/runtime").json()["restartNeeded"] is False
