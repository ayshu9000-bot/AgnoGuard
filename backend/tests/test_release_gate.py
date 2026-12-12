"""The release gate end to end: digests, findings, exceptions, approvals, tokens, targets, pentest."""

import base64
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app import cli
from app.config import settings
from app.db import SessionLocal
from app.digests import tree_digest
from app.main import app
from app.models import Assessment, AuditLog, Product, TestResult, TestRun
from app.testing import evidence

from .conftest import HEADERS, SAMPLE_APP, make_zip, mark_built, signed_in, wait_ready

IMAGE = "b" * 64


@pytest.fixture(autouse=True)
def signing_keys(monkeypatch):
    monkeypatch.setattr(settings, "passport_signing_keys", SecretStr(json.dumps({"k1": base64.b64encode(b"k" * 32).decode()})))
    monkeypatch.setattr(settings, "passport_signing_active_key_id", "k1")


def _product(client, checks=("security",)) -> tuple[str, str]:
    response = client.post(
        "/api/v1/products/zip",
        files={"file": ("a.zip", make_zip(SAMPLE_APP), "application/zip")},
        data={"name": "Gate", "environment": "staging", "riskTier": "tier_2", "checks": list(checks), "ownerEmail": "o@example.com"},
    )
    product_id = response.json()["id"]
    assert wait_ready(client, product_id)["status"] == "ready"
    mark_built(product_id)
    with SessionLocal() as db:
        db.get(Product, product_id).sandbox.image_digest = IMAGE
        assessment_id = db.scalars(select(Assessment.id).where(Assessment.product_id == product_id)).one()
        db.commit()
    return product_id, assessment_id


def _run(product_id: str, assessment_id: str, owner: str, results: list[tuple[str, str | None]], capability="security", **overrides) -> str:
    with SessionLocal() as db:
        product = db.get(Product, product_id)
        run = TestRun(
            product_id=product_id, assessment_id=assessment_id, capability=capability, status="completed",
            target_url="source code", owner_id=owner, source_digest=product.source_digest, artifact_digest=IMAGE,
        )  # fmt: skip
        for key, value in overrides.items():
            setattr(run, key, value)
        db.add(run)
        db.flush()
        run.artifacts = [evidence.store_text(run.id, "report.json", "{}", "report", "Report")]
        for status, severity in results:
            db.add(TestResult(run_id=run.id, product_id=product_id, assessment_id=assessment_id, capability=capability, name=f"{status}-{severity}", status=status, severity=severity, code="R1"))
        db.commit()
        return run.id


def _gate(client, assessment_id: str) -> dict:
    response = client.get(f"/api/v1/release/assessments/{assessment_id}/gate")
    assert response.status_code == 200, response.text
    return response.json()


def test_intake_records_the_source_digest(client, tmp_path):
    product_id, _ = _product(client)
    with SessionLocal() as db:
        assert len(db.get(Product, product_id).source_digest) == 64
    (tmp_path / "a.txt").write_text("one")
    first = tree_digest(tmp_path)
    (tmp_path / "a.txt").write_text("two")
    assert tree_digest(tmp_path) != first


def test_nothing_run_is_never_a_pass(client):
    _, assessment_id = _product(client)
    body = _gate(client, assessment_id)
    assert body["verdict"] != "pass" and body["releasable"] is False


def test_a_clean_run_passes_but_needs_an_independent_approval(client):
    tester = signed_in(client, "tester")
    product_id, assessment_id = _product(client)  # the admin requested this assessment
    _run(product_id, assessment_id, tester.user_id, [("passed", None)])
    body = _gate(client, assessment_id)
    assert body["verdict"] == "pass", body["reasons"]
    assert body["releasable"] is False and body["artifactDigest"] == IMAGE

    url = f"/api/v1/release/assessments/{assessment_id}/approvals"
    assert tester.post(url, json={"decision": "approve"}).status_code == 403  # not an admin
    assert client.post(url, json={"decision": "approve"}).status_code == 403  # requested it
    other = signed_in(client, "admin")
    assert other.post(url, json={"decision": "approve"}).status_code == 201
    assert _gate(client, assessment_id)["releasable"] is True

    # A newer run is something the approver never saw.
    _run(product_id, assessment_id, tester.user_id, [("passed", None)], created_at=datetime.now(UTC) + timedelta(seconds=5))
    body = _gate(client, assessment_id)
    assert body["verdict"] == "pass" and body["releasable"] is False


@pytest.mark.parametrize(
    "overrides",
    [{"source_digest": "c" * 64}, {"source_digest": None}, {"status": "blocked"}],
)
def test_stale_or_unfinished_runs_do_not_pass(client, overrides):
    product_id, assessment_id = _product(client)
    _run(product_id, assessment_id, "usr_x", [("passed", None)], **overrides)
    assert _gate(client, assessment_id)["verdict"] == "inconclusive"


def test_a_runtime_check_must_have_tested_the_current_build(client):
    product_id, assessment_id = _product(client, checks=("api",))
    _run(product_id, assessment_id, "usr_x", [("passed", None)], capability="api", artifact_digest="d" * 64)
    assert _gate(client, assessment_id)["verdict"] == "inconclusive"


def test_changed_evidence_fails_the_gate(client):
    product_id, assessment_id = _product(client)
    run_id = _run(product_id, assessment_id, "usr_x", [("passed", None)])
    (evidence.run_dir(run_id) / "report.json").write_text("edited")
    assert _gate(client, assessment_id)["verdict"] == "fail"


def test_a_high_finding_blocks_until_another_person_approves_an_exception(client):
    tester = signed_in(client, "tester")
    product_id, assessment_id = _product(client)
    _run(product_id, assessment_id, tester.user_id, [("passed", None), ("failed", "high")])
    body = _gate(client, assessment_id)
    assert body["verdict"] == "fail"
    fingerprint = body["findings"][0]["fingerprint"]

    request = {
        "fingerprint": fingerprint,
        "rationale": "Not reachable from any request path.",
        "compensatingControl": "Blocked at the proxy.",
        "expiresAt": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
    }
    too_long = {**request, "expiresAt": (datetime.now(UTC) + timedelta(days=400)).isoformat()}
    assert client.post(f"/api/v1/release/products/{product_id}/exceptions", json=too_long).status_code == 422
    exception_id = client.post(f"/api/v1/release/products/{product_id}/exceptions", json=request).json()["id"]
    assert _gate(client, assessment_id)["verdict"] == "fail"  # pending is not approved
    decision = f"/api/v1/release/exceptions/{exception_id}/decision"
    assert client.post(decision, json={"decision": "approve"}).status_code == 403  # own request
    other = signed_in(client, "admin")
    assert other.post(decision, json={"decision": "approve"}).status_code == 200

    body = _gate(client, assessment_id)
    assert body["verdict"] == "pass", body["reasons"]
    check = body["passport"]["checks"][0]
    assert check["outcome"] == "not-passed"  # the exception did not rewrite the result
    assert body["passport"]["exceptions"][0]["id"] == exception_id

    assert other.post(f"/api/v1/release/exceptions/{exception_id}/revoke").status_code == 200
    assert _gate(client, assessment_id)["verdict"] == "fail"


def test_an_exception_does_not_excuse_an_undecided_result(client):
    product_id, assessment_id = _product(client)
    _run(product_id, assessment_id, "usr_x", [("failed", "high"), ("error", None)])
    fingerprint = _gate(client, assessment_id)["findings"][0]["fingerprint"]
    exception_id = client.post(
        f"/api/v1/release/products/{product_id}/exceptions",
        json={"fingerprint": fingerprint, "rationale": "Accepted for now.", "compensatingControl": "Monitoring.", "expiresAt": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
    ).json()["id"]
    signed_in(client, "admin").post(f"/api/v1/release/exceptions/{exception_id}/decision", json={"decision": "approve"})
    assert _gate(client, assessment_id)["verdict"] != "pass"


def test_ci_token_reads_the_gate_and_nothing_else(client):
    product_id, assessment_id = _product(client)
    created = client.post("/api/v1/release/tokens", json={"name": "jenkins"}).json()
    ci = TestClient(app)
    ci.headers.update({**HEADERS, "Authorization": f"Bearer {created['token']}"})
    assert ci.get(f"/api/v1/release/assessments/{assessment_id}/gate").status_code == 200
    assert ci.get(f"/api/v1/products/{product_id}").status_code == 401
    assert ci.post("/api/v1/release/tokens", json={"name": "x"}).status_code == 401
    assert client.delete(f"/api/v1/release/tokens/{created['id']}").status_code == 200
    assert ci.get(f"/api/v1/release/assessments/{assessment_id}/gate").status_code == 401


def test_passport_of_another_organisation_is_refused(client):
    from app.models import User

    _, assessment_id = _product(client)
    outsider = signed_in(client, "tester")
    with SessionLocal() as db:
        db.get(User, outsider.user_id).organization_id = "org_other"
        db.commit()
    assert outsider.get(f"/api/v1/assessments/{assessment_id}/passport").status_code == 404  # not even that it exists
    assert outsider.get(f"/api/v1/release/assessments/{assessment_id}/gate").status_code == 404
    assert outsider.get(f"/api/v1/assessments/{assessment_id}/passport/diff", params={"baseline_assessment_id": assessment_id}).status_code == 404


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000/api/v1/users", "http://10.0.0.1/", "http://localhost:9/", "http://127.0.0.1:9@evil.example/"])
def test_workbench_refuses_unregistered_targets(client, url):
    for path in ("repeater", "headers-audit", "discover"):
        assert client.post(f"/api/v1/workbench/{path}", json={"url": url}).status_code in (403, 422)


def test_workbench_audits_each_request(client):
    client.post("/api/v1/workbench/headers-audit", json={"url": "http://internal.example/secret?token=abc"})
    with SessionLocal() as db:
        row = db.scalars(select(AuditLog).where(AuditLog.action == "workbench.request").order_by(AuditLog.id.desc())).first()
    assert row.detail["allowed"] is False and "token" not in row.detail["url"]


def test_audit_mode_pentest_needs_an_engagement_approved_by_someone_else(client):
    product_id, _ = _product(client)
    body = {"capability": "security", "options": {"pentest": True, "pentestMode": "audit"}, "approved": True}
    assert client.post(f"/api/v1/products/{product_id}/test-runs", json=body).status_code == 403

    now = datetime.now(UTC)
    engagement = {"targetUrl": "http://127.0.0.1:9", "startsAt": (now - timedelta(minutes=1)).isoformat(), "endsAt": (now + timedelta(hours=1)).isoformat()}
    elsewhere = {**engagement, "targetUrl": "http://example.com"}
    url = f"/api/v1/release/products/{product_id}/pentest-engagements"
    assert client.post(url, json=elsewhere).status_code == 422
    engagement_id = client.post(url, json=engagement).json()["id"]
    decision = f"/api/v1/release/pentest-engagements/{engagement_id}/decision"
    assert client.post(decision, json={"decision": "approve"}).status_code == 403
    assert signed_in(client, "admin").post(decision, json={"decision": "approve"}).status_code == 200

    from app import targets

    with SessionLocal() as db:
        assert targets.active_engagement(db, product_id, "http://127.0.0.1:9/path") is not None
    assert client.post(f"/api/v1/release/pentest-engagements/{engagement_id}/kill").status_code == 200
    with SessionLocal() as db:
        assert targets.active_engagement(db, product_id, "http://127.0.0.1:9") is None


def test_a_stopped_pentest_sends_nothing_more_and_never_passes(tmp_path):
    from app.testing.adapters import pentest_adapter
    from app.testing.adapters.base import RunContext

    context = RunContext(run_id="run_" + "a" * 12, target_url="http://127.0.0.1:9", options={}, work_dir=tmp_path, product_root=None, discovery={}, should_cancel=lambda: True)
    results, _ = pentest_adapter.run_pentest(context, context.target_url, mode="audit")
    assert results and all(r.status != "passed" for r in results)


@pytest.mark.parametrize(
    ("body", "digest", "expected"),
    [
        ({"releasable": True, "verdict": "pass", "reasons": [], "artifactDigest": IMAGE}, None, cli.RELEASABLE),
        ({"releasable": True, "verdict": "pass", "reasons": [], "artifactDigest": IMAGE}, "sha256:" + IMAGE, cli.RELEASABLE),
        ({"releasable": True, "verdict": "pass", "reasons": [], "artifactDigest": IMAGE}, "e" * 64, cli.BLOCKED),
        ({"releasable": False, "verdict": "pass", "reasons": ["waiting"], "artifactDigest": IMAGE}, None, cli.BLOCKED),
        ({"releasable": "yes", "verdict": "pass", "reasons": [], "artifactDigest": IMAGE}, None, cli.BLOCKED),
        ({"unexpected": 1}, None, cli.ERROR),
    ],
)
def test_cli_exit_codes(body, digest, expected):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    with httpx.Client(transport=transport) as http:
        assert cli.gate("http://127.0.0.1:8000", "asm_1", "t", digest, http) == expected


def test_cli_refuses_to_send_a_token_in_clear_text(monkeypatch):
    monkeypatch.setenv("AGNOGUARD_TOKEN", "t")
    assert cli.main(["gate", "asm_1", "--url", "http://agnoguard.example"]) == cli.ERROR
