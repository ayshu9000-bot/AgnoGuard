"""Checks start by themselves once the app is reachable, one at a time, with safe defaults,
and the Assessment card always says what's happening or what to do next."""

import time

import pytest

from app.config import settings

from .conftest import make_zip, wait_ready, wait_run

APP = {"svc/requirements.txt": "fastapi\n", "svc/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"}


def _register(client, checks: str) -> str:
    r = client.post(
        "/api/v1/products/zip",
        files={"file": ("svc.zip", make_zip(APP), "application/zip")},
        data={"name": "auto", "checks": checks, "ownerEmail": "owner@example.com"},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _next(client, pid) -> dict:
    return client.get(f"/api/v1/products/{pid}").json()["assessment"]["next"]


def test_next_message_explains_blocked_state(client, monkeypatch):
    from app.sandbox import docker

    monkeypatch.setattr(docker, "status", lambda: (False, "Docker not running"))
    pid = _register(client, "api,performance")
    wait_ready(client, pid)
    n = _next(client, pid)
    assert n["tone"] == "warning"
    assert n["message"].startswith("Docker not running. Start Docker Desktop")
    client.delete(f"/api/v1/products/{pid}")


def test_checks_start_by_themselves_in_order(client, monkeypatch, perf_target):
    from app.testing import service as testing

    monkeypatch.setattr(settings, "auto_run_checks", True)
    monkeypatch.setattr(settings, "auto_agent_workflow", False)  # this file tests the fixed-adapter autorun, not the agent workflow
    monkeypatch.setattr(settings, "auto_security_scan", False)  # the source scan has its own tests (test_security_adapter.py)
    monkeypatch.setattr(testing, "AUTO_OPTIONS", {"api": {"maxSeconds": 15, "seed": 7}, "performance": {}})  # shorter API run
    pid = _register(client, "ui,api,performance,security")
    wait_ready(client, pid)
    assert _next(client, pid)["message"].startswith(("Needs sandbox", "Docker", "The sandbox", "Nothing can run", "Building", "Ready: click Run on Security"))

    # A live URL makes the app reachable: the API check starts at once, read-only, no approval.
    body = client.put(f"/api/v1/products/{pid}/target", json={"url": perf_target, "environment": "staging", "authorized": True}).json()
    api = next(c for c in body["assessment"]["checks"] if c["key"] == "api")
    assert api["status"] == "running" and api["runId"]
    assert "Running the API check" in body["assessment"]["next"]["message"]
    run = client.get(f"/test-runs/{api['runId']}".replace("/test-runs", "/api/v1/test-runs")).json()
    assert run["options"]["allowStateChanging"] is False and run["approvedBy"] is None

    # When it finishes, performance follows on its own, with default (normal) load.
    wait_run(client, api["runId"])
    deadline = time.time() + 20
    perf = None
    while time.time() < deadline:
        perf = next(c for c in client.get(f"/api/v1/products/{pid}").json()["assessment"]["checks"] if c["key"] == "performance")
        if perf["runId"]:
            break
        time.sleep(0.3)
    assert perf and perf["runId"], "performance did not start after the API check"
    prun = client.get(f"/api/v1/test-runs/{perf['runId']}").json()
    assert prun["options"]["users"] == 10 and prun["options"]["durationSeconds"] == 60 and prun["approvedBy"] is None
    client.post(f"/api/v1/test-runs/{perf['runId']}/cancel")  # don't wait a full minute
    wait_run(client, perf["runId"])

    # Each check runs once per assessment: nothing new starts afterwards.
    time.sleep(1)
    runs = client.get(f"/api/v1/products/{pid}/test-runs").json()["items"]
    assert len(runs) == 2
    n = _next(client, pid)
    # UI is skipped for an API-only app; the source scan is left to start by hand here (auto_security_scan off).
    assert n["message"] == "Ready: click Run on Security."
    client.delete(f"/api/v1/products/{pid}")


def test_desktop_app_says_nothing_to_test(client):
    r = client.post(
        "/api/v1/products/zip",
        files={"file": ("d.zip", make_zip({"bank/app.py": "import tkinter as tk\n"}), "application/zip")},
        data={"name": "desk", "checks": "ui,api,performance", "ownerEmail": "owner@example.com"},
    )
    pid = r.json()["id"]
    wait_ready(client, pid)
    n = _next(client, pid)
    assert n == {"message": "Nothing to test here: Desktop app · no web server.", "tone": "warning"}
    client.delete(f"/api/v1/products/{pid}")


@pytest.fixture(scope="module")
def perf_target():
    from tests.targets.buggy_api import app as buggy

    from .conftest import _serve

    server, url = _serve(buggy)
    yield url
    server.should_exit = True
