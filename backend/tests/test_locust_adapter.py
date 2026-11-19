"""Performance testing (Locust): limits, endpoint choice, stats parsing, and real runs."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.testing.adapters.locust_adapter import PerformanceOptions, parse_stats, spec_get_paths

from .conftest import _serve, make_zip, wait_ready, wait_run


# ── Limits ───────────────────────────────────────────────────────────────────
def test_defaults_are_conservative_and_need_no_approval():
    o = PerformanceOptions()
    assert (o.users, o.duration_seconds, o.total_rps) == (10, 60, 10.0)
    assert not o.needs_approval()


@pytest.mark.parametrize(
    "options",
    [{"users": 51}, {"durationSeconds": 301}, {"spawnRate": 20}, {"users": 50, "ratePerUser": 3}, {"paths": ["https://evil.com/x"]}, {"paths": ["//evil.com"]}],
)
def test_hard_caps_cannot_be_exceeded(options):
    with pytest.raises(ValidationError):
        PerformanceOptions.model_validate(options)


@pytest.mark.parametrize(("options", "approval"), [({"users": 20}, False), ({"users": 21}, True), ({"durationSeconds": 180}, True), ({"users": 10, "ratePerUser": 3}, True)])
def test_high_load_needs_approval(options, approval):
    assert PerformanceOptions.model_validate(options).needs_approval() is approval


def test_spec_paths_get_only_with_sample_ids():
    spec = {
        "openapi": "3.1.0",
        "servers": [{"url": "https://example.com/api/v1"}],
        "paths": {"/items": {"get": {}, "post": {}}, "/items/{id}": {"get": {}}, "/orders": {"post": {}}},
    }
    assert spec_get_paths(spec) == ["/api/v1/items", "/api/v1/items/1"]


STATS = """Type,Name,Request Count,Failure Count,Median Response Time,Average Response Time,Min Response Time,Max Response Time,Average Content Size,Requests/s,Failures/s,50%,66%,75%,80%,90%,95%,98%,99%,99.9%,99.99%,100%
GET,/fast,100,0,5,6,2,40,11,10.0,0.0,5,6,7,8,9,12,20,30,40,40,40
GET,/slow,50,5,410,420,400,900,11,5.0,0.5,410,420,430,440,450,480,600,800,900,900,900
,Aggregated,150,5,10,140,2,900,11,15.0,0.5,10,20,400,410,430,450,500,700,900,900,900
"""
FAILURES = "Method,Name,Error,Occurrences\nGET,/slow,Server error 503,5\n"


def test_parse_stats(tmp: Path):
    (tmp / "s.csv").write_text(STATS, encoding="utf-8")
    (tmp / "f.csv").write_text(FAILURES, encoding="utf-8")
    results, summary, metrics = parse_stats(tmp / "s.csv", tmp / "f.csv", PerformanceOptions(p95Ms=300, maxErrorRate=1), None)
    by_name = {r.name: r for r in results}
    assert by_name["Response time (p95)"].status == "failed" and by_name["Response time (p95)"].actual.startswith("450 ms")
    assert by_name["Error rate"].status == "failed" and by_name["Error rate"].severity == "high"  # 3.33% > 1%
    assert by_name["GET /fast"].status == "passed"
    assert by_name["GET /slow"].status == "failed"
    assert any(r.code == "PERF-FAIL" and "503" in r.name for r in results)
    assert summary == {**summary, "requests": 150, "rps": 15.0, "p95Ms": 450, "errorRate": 3.33, "aborted": False}
    assert metrics["thresholds"] == {"p95Ms": 300, "maxErrorRate": 1}
    assert [e["name"] for e in metrics["endpoints"]] == ["GET /fast", "GET /slow"]


def test_safety_stop_is_reported_as_failure(tmp: Path):
    (tmp / "s.csv").write_text(STATS, encoding="utf-8")
    results, summary, _ = parse_stats(tmp / "s.csv", tmp / "none.csv", PerformanceOptions(), {"failRatio": 0.9, "requests": 40})
    assert summary["aborted"] is True
    assert any(r.code == "PERF-ABORT" and r.status == "failed" for r in results)


# ── Real Locust runs through the API ─────────────────────────────────────────
@pytest.fixture(scope="module")
def perf_url():
    from tests.targets.perf_api import app as perf

    server, url = _serve(perf)
    yield url
    server.should_exit = True


def _product(client, target: str, environment: str = "staging") -> str:
    pid = client.post(
        "/api/v1/products/zip",
        files={"file": ("p.zip", make_zip({"svc/requirements.txt": "fastapi\n", "svc/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"}), "application/zip")},
        data={"name": "Perf", "checks": "performance", "ownerEmail": "owner@example.com"},
    ).json()["id"]
    assert wait_ready(client, pid)["status"] == "ready"
    r = client.put(f"/api/v1/products/{pid}/target", json={"url": target, "environment": environment, "authorized": True})
    assert r.status_code == 200, r.text
    return pid


def _start(client, pid, approved=False, **options):
    return client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "performance", "options": options, "approved": approved})


def test_high_load_refused_without_approval(client, perf_url):
    pid = _product(client, perf_url)
    r = _start(client, pid, users=30, durationSeconds=15)
    assert r.status_code == 422 and "Approval required" in r.json()["detail"]
    r = _start(client, pid, users=50, ratePerUser=5)
    assert r.status_code == 422 and "Too much load" in r.json()["detail"]
    client.delete(f"/api/v1/products/{pid}")


def test_production_refused(client, perf_url):
    pid = _product(client, perf_url, environment="production")
    assert _start(client, pid, durationSeconds=15).status_code == 409
    client.delete(f"/api/v1/products/{pid}")


def test_real_load_test_measures_and_flags_slow_endpoint(client, perf_url):
    pid = _product(client, perf_url)
    r = _start(client, pid, users=4, spawnRate=4, durationSeconds=15, ratePerUser=2, paths=["/fast", "/slow"], p95Ms=300)
    assert r.status_code == 201, r.text
    assert r.json()["assessmentId"]  # linked to the assessment's performance check
    run = wait_run(client, r.json()["id"], timeout=120)
    assert run["status"] == "completed", run
    assert run["tool"] == "locust" and run["toolVersion"] == "2.47.0"
    s = run["summary"]
    assert s["requests"] > 20 and s["errorRate"] == 0
    by_name = {x["name"]: x for x in run["results"]}
    assert by_name["GET /fast"]["status"] == "passed"
    assert by_name["GET /slow"]["status"] == "failed"  # 400 ms > 300 ms threshold
    assert by_name["Response time (p95)"]["status"] == "failed"
    assert {a["name"] for a in run["artifacts"]} >= {"locust-stats.csv", "locust-config.json"}
    assert run["metrics"]["total"]["p95Ms"] >= 300

    product = client.get(f"/api/v1/products/{pid}").json()
    check = next(c for c in product["assessment"]["checks"] if c["key"] == "performance")
    assert check["status"] == "done" and check["runId"] == run["id"]
    client.delete(f"/api/v1/products/{pid}")


def test_failing_app_triggers_safety_stop(client, perf_url):
    pid = _product(client, perf_url)
    r = _start(client, pid, users=5, spawnRate=5, durationSeconds=60, ratePerUser=4, paths=["/boom"])
    run = wait_run(client, r.json()["id"], timeout=120)
    assert run["status"] == "completed", run
    assert run["summary"]["aborted"] is True
    assert run["summary"]["errorRate"] > 50
    assert any(x["code"] == "PERF-ABORT" for x in run["results"])
    assert run["statusDetail"] == "Stopped early: too many errors"
    # Stopped long before the 60 s limit.
    from datetime import datetime

    took = datetime.fromisoformat(run["finishedAt"]) - datetime.fromisoformat(run["startedAt"])
    assert took.total_seconds() < 40
    client.delete(f"/api/v1/products/{pid}")
