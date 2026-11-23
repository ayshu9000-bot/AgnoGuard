"""Testing Agent: plain-language request -> validated plan -> approved -> runs in order.
The AI is scripted here; real runs use the model from backend/.env."""

import json
import time
from types import SimpleNamespace

import pytest

from app import ai_settings, planner
from app.sandbox import docker

from .conftest import make_zip, wait_ready, wait_run

APP = {"svc/requirements.txt": "fastapi\n", "svc/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"}


def _product(**discovery):
    return SimpleNamespace(
        status="ready", source_root="svc", discovery={"applicationType": "full-stack", "languages": [{"name": "Python"}], "frameworks": ["FastAPI"], "apiSpecs": [{"operations": 4}], **discovery},
        target_url=None, target_environment=None, target_authorized_at=None, sandbox=SimpleNamespace(status="running", url="http://127.0.0.1:9"),
    )  # fmt: skip


def _plan(reply: dict):
    return planner.build_plan(planner.parse(json.dumps(reply)), _product())


def test_plan_keeps_only_known_checks_and_allowed_settings():
    summary, items, not_planned = _plan({
        "summary": "Checks login and load.",
        "items": [
            {"capability": "performance", "title": "Load", "why": "50 users", "settings": {"users": 50, "durationSeconds": 60, "headers": {"X": "1"}, "maxRedirects": 5}},
            {"capability": "ui", "title": "Flows", "why": "login", "settings": {"goals": ["Log in and open the profile page"], "maxPages": 10}},
            {"capability": "shell", "title": "Run rm -rf", "why": "x", "settings": {"cmd": "rm -rf /"}},
            {"capability": "ui", "title": "Second UI item", "why": "duplicate", "settings": {}},
        ],
        "notPlanned": [{"what": "Mobile app", "why": "Only web apps and APIs"}],
    })  # fmt: skip
    assert summary == "Checks login and load."
    assert [i["capability"] for i in items] == ["ui", "performance"]  # fixed order, load last, duplicate dropped
    perf = next(i for i in items if i["capability"] == "performance")
    assert perf["options"]["users"] == 50 and "headers" not in perf["options"] and "maxRedirects" not in perf["options"]  # not allow-listed
    assert perf["needsApproval"] is True  # above 20 users: the owner must approve; the AI can't
    ui = next(i for i in items if i["capability"] == "ui")
    assert ui["options"]["goals"] == ["Log in and open the profile page"] and ui["needsApproval"] is False
    assert {"what": "Mobile app", "why": "Only web apps and APIs"} in not_planned
    assert any("no such check" in n["why"] for n in not_planned)  # the invented check is reported, never run


def test_settings_above_the_hard_limits_fall_back_to_defaults_and_say_so():
    _, items, _ = _plan({"items": [{"capability": "performance", "title": "Huge", "why": "x", "settings": {"users": 5000, "durationSeconds": 99999}}]})
    perf = items[0]
    assert perf["options"]["users"] == 10 and perf["options"]["durationSeconds"] == 60  # defaults, not the AI's numbers
    assert "weren't allowed" in perf["detail"]


def test_approval_flags_are_computed_from_the_settings_not_trusted_from_the_ai():
    _, items, _ = _plan({"items": [
        {"capability": "api", "title": "API", "why": "x", "settings": {"allowStateChanging": True}, "needsApproval": False},
        {"capability": "security", "title": "Scan", "why": "x", "settings": {"web": False}},
    ]})  # fmt: skip
    by = {i["capability"]: i for i in items}
    assert by["api"]["needsApproval"] is True and by["security"]["needsApproval"] is False


def test_unusable_replies_are_rejected():
    for bad in ("no json here", "{not json}", '{"items": "x"}'):
        with pytest.raises(Exception):  # noqa: B017 - ValueError / ValidationError, both handled by the job
            planner.parse(bad)


def test_the_prompt_has_facts_and_the_request_but_no_repository_text():
    p = _product()
    text = planner.build_input(p, "check checkout. My key is sk-ant-abcdefghijklmnop1234567890")
    assert '"appType": "full-stack"' in text and "check checkout" in text and "apiOperations" in text
    assert "sk-ant-abcdefghij" not in text  # redacted before it leaves the backend


def _register(client) -> str:
    r = client.post("/api/v1/products/zip", files={"file": ("svc.zip", make_zip(APP), "application/zip")}, data={"name": "plan", "checks": "api", "ownerEmail": "owner@example.com"})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    wait_ready(client, pid)
    return pid


def _wait_plan(client, plan_id: str, states: tuple[str, ...], timeout: float = 90) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/v1/plans/{plan_id}").json()
        if body["status"] in states:
            return body
        time.sleep(0.4)
    raise AssertionError(f"plan stayed {body['status']}")


@pytest.fixture
def scripted_ai(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "auto_run_checks", False)
    monkeypatch.setattr(ai_settings, "get_api_key", lambda: "test-key")
    replies: list[dict] = []
    monkeypatch.setattr(planner, "ask_model", lambda prompt: (json.dumps(replies[-1]), "scripted-model"))
    return replies


def test_needs_an_ai_key(client, monkeypatch):
    monkeypatch.setattr(ai_settings, "get_api_key", lambda: None)
    pid = _register(client)
    r = client.post(f"/api/v1/products/{pid}/plans", json={"request": "check the login flow"})
    assert r.status_code == 422 and "AI key" in r.json()["detail"]
    client.delete(f"/api/v1/products/{pid}")


def test_request_must_say_something(client, scripted_ai):
    pid = _register(client)
    assert client.post(f"/api/v1/products/{pid}/plans", json={"request": "  hi "}).status_code == 422
    client.delete(f"/api/v1/products/{pid}")


def test_plan_needing_approval_is_refused_without_it(client, scripted_ai):
    scripted_ai.append({"summary": "Tries every endpoint, including writes.", "items": [{"capability": "api", "title": "API", "why": "writes", "settings": {"allowStateChanging": True}}]})
    pid = _register(client)
    plan = client.post(f"/api/v1/products/{pid}/plans", json={"request": "test the API including creating and deleting things"}).json()
    ready = _wait_plan(client, plan["id"], ("ready", "failed"))
    assert ready["status"] == "ready" and ready["needsApproval"] is True and ready["model"] == "scripted-model"
    refused = client.post(f"/api/v1/plans/{plan['id']}/run", json={"approved": False})
    assert refused.status_code == 422 and "Approval required for: API" in refused.json()["detail"]
    assert client.get(f"/api/v1/plans/{plan['id']}").json()["status"] == "ready"  # nothing started
    assert client.get(f"/api/v1/products/{pid}/test-runs").json()["items"] == []
    client.delete(f"/api/v1/products/{pid}")


def test_nothing_that_fits_is_reported_not_invented(client, scripted_ai):
    scripted_ai.append({"summary": "", "items": [{"capability": "pentest", "title": "x", "why": "x", "settings": {}}], "notPlanned": [{"what": "Native mobile app", "why": "Not supported"}]})
    pid = _register(client)
    plan = client.post(f"/api/v1/products/{pid}/plans", json={"request": "test our iPhone app"}).json()
    done = _wait_plan(client, plan["id"], ("failed", "ready"))
    assert done["status"] == "failed" and "None of AgnoGuard's checks fit" in done["error"]
    assert {n["what"] for n in done["notPlanned"]} >= {"Native mobile app"} and done["items"] == []
    client.delete(f"/api/v1/products/{pid}")


def test_running_a_plan_starts_items_one_at_a_time_and_finishes(client, scripted_ai, no_spec_url, monkeypatch):
    monkeypatch.setattr(docker, "status", lambda: (False, "Docker not running"))  # the security item ends blocked, fast
    scripted_ai.append({
        "summary": "A light load test and a source scan.",
        "items": [
            {"capability": "security", "title": "Scan", "why": "source", "settings": {"web": False}},
            {"capability": "performance", "title": "Light load", "why": "check speed", "settings": {"users": 3, "durationSeconds": 15, "paths": ["/"]}},
        ],
    })  # fmt: skip
    pid = _register(client)
    plan = client.post(f"/api/v1/products/{pid}/plans", json={"request": "check it is fast with a few users and scan the code"}).json()
    ready = _wait_plan(client, plan["id"], ("ready", "failed"))
    assert [i["capability"] for i in ready["items"]] == ["performance", "security"]  # load last

    # The running app is needed first.
    early = client.post(f"/api/v1/plans/{plan['id']}/run", json={"approved": False})
    assert early.status_code == 409 and "isn't running" in early.json()["detail"]
    client.put(f"/api/v1/products/{pid}/target", json={"url": no_spec_url, "environment": "staging", "authorized": True})

    started = client.post(f"/api/v1/plans/{plan['id']}/run", json={"approved": False})
    assert started.status_code == 200, started.text
    first = started.json()
    assert first["status"] == "running" and [i["status"] for i in first["items"]] == ["running", "planned"]  # one at a time
    done = _wait_plan(client, plan["id"], ("done", "cancelled"), timeout=120)
    assert done["status"] == "done"
    perf, sec = done["items"]
    assert perf["status"] == "done" and perf["runId"] and sec["status"] == "blocked" and "Docker" in (sec["detail"] or "")  # blocked is never "done"
    assert wait_run(client, perf["runId"])["capability"] == "performance"
    assert len(client.get(f"/api/v1/products/{pid}/test-runs").json()["items"]) == 2
    client.delete(f"/api/v1/products/{pid}")


def test_a_plan_can_be_stopped(client, scripted_ai, no_spec_url):
    scripted_ai.append({"summary": "Load", "items": [{"capability": "performance", "title": "Load", "why": "x", "settings": {"users": 3, "durationSeconds": 60}}]})
    pid = _register(client)
    client.put(f"/api/v1/products/{pid}/target", json={"url": no_spec_url, "environment": "staging", "authorized": True})
    plan = client.post(f"/api/v1/products/{pid}/plans", json={"request": "see how it handles a little load"}).json()
    _wait_plan(client, plan["id"], ("ready",))
    client.post(f"/api/v1/plans/{plan['id']}/run", json={"approved": False})
    stopped = client.post(f"/api/v1/plans/{plan['id']}/cancel").json()
    assert stopped["status"] == "cancelled"
    run_id = client.get(f"/api/v1/plans/{plan['id']}").json()["items"][0]["runId"]
    assert wait_run(client, run_id)["status"] == "cancelled"
    assert client.post(f"/api/v1/plans/{plan['id']}/cancel").status_code == 409  # not active any more
    client.delete(f"/api/v1/products/{pid}")
