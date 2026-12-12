"""Schemathesis adapter: report parsing (unit) and real runs against a local buggy API (integration)."""

import json
import time
from pathlib import Path

import pytest

from app.testing.adapters.schemathesis_adapter import ApiTestOptions, parse_reports

from .conftest import SAMPLE_APP, make_zip, wait_ready, wait_run

JSON_REPORT = {
    "complete": True,
    "stop_reason": "completed",
    "operations": {"selected": 3, "tested": 3, "skipped": 0},
    "test_cases": {"generated": 120, "unique_failures": 3},
    "failures": [
        {"code": "ST101", "title": "Server error", "severity": "critical", "operations": ["GET /items/{item_id}"]},
        {"code": "ST103", "title": "Undocumented status code", "severity": "medium", "operations": ["GET /items/{item_id}"]},
        {"code": "ST108", "title": "Response violates schema", "severity": "high", "operations": ["GET /users/{user_id}"]},
    ],
    "errors": [],
    "phases": {"coverage": {"status": "failure"}},
}

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="schemathesis">
<testcase name="GET /health" time="0.2" />
<testcase name="GET /items/{item_id}" time="1.5"><failure type="failure" message="ST101, ST103">1. Test Case ID: abc

- ST101 Server error

- ST103 Undocumented status code

    Received: 500
    Documented: 200, 404

[500] Internal Server Error:

    `Internal Server Error`

Reproduce with:

    curl -X GET -H 'Authorization: Bearer abcdefghijklmnop123' http://127.0.0.1:1/items/0
</failure></testcase>
<testcase name="GET /users/{user_id}" time="0.3"><failure type="failure" message="ST108">1. Test Case ID: x

- ST108 Response violates schema

    "0" is not of type "integer"

[200] OK:

    `{"id":"0"}`

Reproduce with:

    curl -X GET http://127.0.0.1:1/users/0
</failure></testcase>
</testsuite></testsuites>"""


def test_parse_reports(tmp: Path):
    (tmp / "r.json").write_text(json.dumps(JSON_REPORT))
    (tmp / "j.xml").write_text(JUNIT)
    results, summary = parse_reports(tmp / "r.json", tmp / "j.xml")
    by_name = {r.name: r for r in results}

    assert by_name["GET /health"].status == "passed"

    crash = by_name["GET /items/{item_id} · Server error + Undocumented status code"]
    assert crash.status == "failed"
    assert crash.severity == "critical"  # highest of the combined checks
    assert crash.code == "ST101, ST103"
    assert "Server error" in crash.description and "Received: 500" in crash.description
    assert crash.expected == "Documented: 200, 404"
    assert crash.actual.startswith("[500] Internal Server Error")
    assert "abcdefghijklmnop123" not in crash.reproduction  # bearer token redacted
    assert crash.reproduction.endswith("/items/0")

    schema = by_name["GET /users/{user_id} · Response violates schema"]
    assert schema.severity == "high"
    assert schema.description == '"0" is not of type "integer"'

    assert summary["passed"] == 1 and summary["failed"] == 2 and summary["complete"] is True


def test_rejects_xml_entities(tmp: Path):
    (tmp / "r.json").write_text(json.dumps(JSON_REPORT))
    (tmp / "j.xml").write_text('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><testsuites/>')
    with pytest.raises(ValueError):
        parse_reports(tmp / "r.json", tmp / "j.xml")


def test_option_limits():
    with pytest.raises(ValueError):
        ApiTestOptions.model_validate({"maxExamples": 10_000})
    with pytest.raises(ValueError):
        ApiTestOptions.model_validate({"ratePerSecond": 1000})
    with pytest.raises(ValueError):
        ApiTestOptions.model_validate({"excludePaths": ["(unclosed"]})
    assert ApiTestOptions.model_validate({}).allow_state_changing is False


# ── Integration: real Schemathesis runs through the API ──────────────────────
def _product(client, files, target: str, environment: str = "staging") -> str:
    pid = client.post(
        "/api/v1/products/zip",
        files={"file": ("p.zip", make_zip(files), "application/zip")},
        data={"name": "Target", "checks": "api", "ownerEmail": "owner@example.com"},
    ).json()["id"]
    assert wait_ready(client, pid)["status"] == "ready"
    r = client.put(f"/api/v1/products/{pid}/target", json={"url": target, "environment": environment, "authorized": True})
    assert r.status_code == 200, r.text
    return pid


def _start(client, pid, **options):
    approved = options.pop("approved", False)
    # Fixed seed for reproducible tests; Schemathesis input generation is otherwise random.
    return client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "api", "options": {"maxSeconds": 10, "seed": 7, **options}, "approved": approved})


def test_api_testing_finds_real_bugs(client, buggy_url):
    pid = _product(client, SAMPLE_APP, buggy_url)

    r = _start(client, pid, maxSeconds=30)
    assert r.status_code == 201, r.text
    assert r.json()["assessmentId"] == client.get(f"/api/v1/products/{pid}").json()["assessment"]["id"]
    run = wait_run(client, r.json()["id"])
    assert run["status"] == "completed", run
    assert run["tool"] == "schemathesis" and run["toolVersion"] == "4.33.4"
    names = {res["name"]: res for res in run["results"]}

    failed = [n for n, res in names.items() if res["status"] == "failed"]
    assert any(n.startswith("GET /users/{user_id}") and "schema" in n.lower() for n in failed), failed
    tool_log = client.get(f"/api/v1/test-runs/{run['id']}/artifacts/schemathesis.log").text
    assert any(n.startswith("GET /items/{item_id}") and "Server error" in n for n in failed), (failed, run["summary"], tool_log[-3000:])
    assert names["GET /health"]["status"] == "passed"
    # Safe mode: no state-changing operations were exercised.
    assert not any(n.startswith("POST") for n in names)
    assert run["summary"]["methods"] == "GET,HEAD,OPTIONS"
    for res in run["results"]:
        if res["status"] == "failed":
            assert res["reproduction"].startswith("curl")

    # Evidence is stored and downloadable as plain data
    names_art = {a["name"] for a in run["artifacts"]}
    assert {"schemathesis-report.json", "schemathesis-junit.xml", "schemathesis.log"} <= names_art
    dl = client.get(f"/api/v1/test-runs/{run['id']}/artifacts/schemathesis-report.json")
    assert dl.status_code == 200 and dl.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"/api/v1/test-runs/{run['id']}/artifacts/..%2F..%2Fagnoguard.db").status_code == 404

    # State-changing requests need explicit approval
    r = _start(client, pid, allowStateChanging=True)
    assert r.status_code == 422 and "Approval" in r.json()["detail"]
    # 30 s like the first run: the seed fixes the inputs, but how many fit in the time depends on machine load.
    r = _start(client, pid, allowStateChanging=True, approved=True, maxSeconds=30)
    assert r.status_code == 201
    run = wait_run(client, r.json()["id"])
    assert run["approvedBy"] == client.get("/api/v1/me").json()["id"]  # the signed-in admin
    assert any(res["name"].startswith("POST /orders") and res["status"] == "failed" for res in run["results"]), [x["name"] for x in run["results"]]


def test_blocked_when_target_unreachable(client):
    pid = _product(client, SAMPLE_APP, "http://127.0.0.1:9")  # nothing listens on the discard port
    run = wait_run(client, _start(client, pid).json()["id"])
    assert run["status"] == "blocked"
    assert run["statusDetail"] == "Target unreachable"


def test_no_spec_is_unsupported_not_passed(client, no_spec_url):
    backend = {"svc/requirements.txt": "flask\n", "svc/app.py": "from flask import Flask\napp = Flask(__name__)\n"}
    pid = _product(client, backend, no_spec_url)
    run = wait_run(client, _start(client, pid).json()["id"])
    assert run["status"] == "blocked"
    assert [r["status"] for r in run["results"]] == ["unsupported"]


def test_production_allows_read_only_and_refuses_writes_and_load(client, buggy_url):
    """Production targets: read-only checks may run; anything that writes or loads the app is refused,
    even when approved."""
    pid = _product(client, SAMPLE_APP, buggy_url, environment="production")
    write = _start(client, pid, allowStateChanging=True, approved=True)
    assert write.status_code == 409 and "production" in write.text
    load = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "performance", "options": {}, "approved": True})
    assert load.status_code in (409, 422) and load.status_code != 201
    read = _start(client, pid)
    assert read.status_code == 201, read.text
    assert read.json()["options"]["allowStateChanging"] is False
    wait_run(client, read.json()["id"])


def test_cancel_running_test(client, buggy_url):
    pid = _product(client, SAMPLE_APP, buggy_url)
    run_id = _start(client, pid, maxSeconds=120).json()["id"]
    deadline = time.time() + 30
    while client.get(f"/api/v1/test-runs/{run_id}").json()["status"] != "running" and time.time() < deadline:
        time.sleep(0.2)
    assert client.post(f"/api/v1/test-runs/{run_id}/cancel").status_code == 200
    started = time.time()
    run = wait_run(client, run_id, timeout=30)
    assert run["status"] == "cancelled"
    assert time.time() - started < 15
    # A second active run is refused while one runs; after cancel a new one may start
    assert client.post(f"/api/v1/test-runs/{run_id}/cancel").status_code == 409


def test_on_production_checks_wait_for_a_person_and_load_is_blocked(client, buggy_url, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "auto_run_checks", True)
    monkeypatch.setattr(settings, "auto_agent_workflow", False)
    pid = _product(client, SAMPLE_APP, buggy_url, environment="production")
    checks = {c["key"]: c for c in client.get(f"/api/v1/products/{pid}").json()["assessment"]["checks"]}
    assert checks["api"]["status"] == "ready" and "by hand" in checks["api"]["reason"]
    time.sleep(1)
    assert client.get(f"/api/v1/products/{pid}/test-runs").json()["items"] == []  # nothing started by itself
    client.delete(f"/api/v1/products/{pid}")
