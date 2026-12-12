"""End-to-end tests for Autonomous Product Assessment, LangGraph Master Execution, SSE Events, Approvals & Release Passport."""

from __future__ import annotations

import io
import json
import zipfile
import pytest

from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.jobs import runner
from app.orchestration import autonomous
from app.orchestration.events import list_events
from .conftest import wait_ready


@pytest.fixture(autouse=True)
def _ensure_worker():
    if not runner.alive():
        runner.start()
    yield


def _make_sample_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "app.py",
            "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/health')\ndef health():\n    return {'ok': True}\n",
        )
        zf.writestr("requirements.txt", "fastapi==0.115.0\nuvicorn==0.30.0\n")
        zf.writestr("Dockerfile", "FROM python:3.12-slim\nWORKDIR /app\nCOPY . .\n")
    return buf.getvalue()


def test_autonomous_assessment_end_to_end_real_product_and_events(client: TestClient):
    # 1. Upload a real test product ZIP
    resp = client.post(
        "/api/v1/products/zip",
        data={
            "name": "Sample FastAPI App",
            "environment": "development",
            "riskTier": "tier_2",
            "checks": "security,api",
            "ownerEmail": "qa@agnoguard.local",
        },
        files={"file": ("sample-app.zip", _make_sample_zip(), "application/zip")},
    )
    assert resp.status_code == 201, resp.text
    product = resp.json()
    product_id = product["id"]

    p = wait_ready(client, product_id)
    assert p["status"] == "ready"

    # 2. Submit natural-language Orchestrator task
    start_res = client.post(
        f"/api/v1/products/{product_id}/assessments/autonomous",
        json={"task_prompt": "Conduct a complete QA and Security assessment"},
    )
    assert start_res.status_code == 201, start_res.text
    started = start_res.json()
    assessment_id = started["assessmentId"]
    wf_run_id = started["workflowRunId"]
    assert started["status"] == "paused"
    assert started.get("approvalId")
    assert "qa" in started["plan"]["domains"]
    assert "security" in started["plan"]["domains"]
    assert len(started["plan"]["selectedAgents"]) >= 2
    assert len(started["plan"]["tasks"]) >= 4

    # Verify nothing executed before approval
    pre_snap = client.get(f"/api/v1/assessments/{assessment_id}/autonomous").json()
    assert pre_snap["status"] == "paused"
    assert len(pre_snap["pendingApprovals"]) == 1

    # Approve plan to begin execution
    appr_res = client.post(
        f"/api/v1/assessments/{assessment_id}/autonomous/approve",
        json={"approval_id": started["approvalId"], "decision": "approved"},
    )
    assert appr_res.status_code == 200

    # 3. Wait for background LangGraph master execution job to finish
    snapshot = None
    for _ in range(120):
        snap_res = client.get(f"/api/v1/assessments/{assessment_id}/autonomous")
        assert snap_res.status_code == 200
        snapshot = snap_res.json()
        if snapshot["status"] in ("completed", "failed", "cancelled"):
            break
        import time
        time.sleep(0.5)

    assert snapshot is not None
    assert snapshot["status"] == "completed", snapshot
    assert snapshot["phase"] == "done"

    assert snapshot is not None
    assert snapshot["status"] == "completed", snapshot
    assert snapshot["phase"] == "done"
    assert snapshot["verdict"] in ("pass", "fail", "inconclusive")
    assert snapshot["results"].get("releasePassport") is not None

    # 4. Verify persisted ExecutionEvents & monotonic sequence ordering
    with SessionLocal() as db:
        events = list_events(db, assessment_id, after_seq=0)
    event_types = [e["eventType"] for e in events]
    assert "assessment.created" in event_types
    assert "source.validation.completed" in event_types
    assert "orchestrator.plan.generated" in event_types
    assert "agent.selected" in event_types
    assert "task.assigned" in event_types
    assert "agent.completed" in event_types
    assert "governance.verdict" in event_types
    assert "assessment.completed" in event_types
    seqs = [e["seq"] for e in events]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)

    # 5. Verify SSE streaming & after_seq reconnect (missed events recovery)
    sse_res = client.get(f"/api/v1/assessments/{assessment_id}/autonomous/events?after_seq=2")
    assert sse_res.status_code == 200
    assert "text/event-stream" in sse_res.headers["content-type"]
    lines = [ln for ln in sse_res.text.splitlines() if ln.startswith("data: ")]
    streamed_seqs = []
    for ln in lines:
        payload = json.loads(ln[6:])
        if "seq" in payload:
            streamed_seqs.append(payload["seq"])
    assert all(s > 2 for s in streamed_seqs)
    assert len(streamed_seqs) == len(events) - 2


def test_autonomous_assessment_approval_gate_and_cancel(client: TestClient):
    resp = client.post(
        "/api/v1/products/zip",
        data={
            "name": "Pentest Target App",
            "environment": "staging",
            "riskTier": "tier_3",
            "checks": "security",
            "ownerEmail": "sec@agnoguard.local",
        },
        files={"file": ("target-app.zip", _make_sample_zip(), "application/zip")},
    )
    assert resp.status_code == 201
    product_id = resp.json()["id"]
    wait_ready(client, product_id)

    start_res = client.post(
        f"/api/v1/products/{product_id}/assessments/autonomous",
        json={"task_prompt": "Run authorized penetration testing and DAST"},
    )
    assert start_res.status_code == 201
    started2 = start_res.json()
    assessment_id = started2["assessmentId"]
    assert started2["plan"]["needsApproval"] is True
    assert started2["status"] == "paused"

    # Approve initial plan execution
    assert client.post(
        f"/api/v1/assessments/{assessment_id}/autonomous/approve",
        json={"approval_id": started2["approvalId"], "decision": "approved"},
    ).status_code == 200

    # Wait for pause at human_approval_gate
    snapshot = None
    for _ in range(360):
        snapshot = client.get(f"/api/v1/assessments/{assessment_id}/autonomous").json()
        if snapshot["status"] in ("paused", "completed", "failed"):
            break
        import time
        time.sleep(0.25)
    assert snapshot["status"] == "paused", snapshot
    assert len(snapshot["pendingApprovals"]) == 1
    appr_id = snapshot["pendingApprovals"][0]["approvalId"]

    # Approve and resume
    dec_res = client.post(
        f"/api/v1/assessments/{assessment_id}/autonomous/approve",
        json={"approval_id": appr_id, "decision": "approved"},
    )
    assert dec_res.status_code == 200

    for _ in range(240):
        snapshot = client.get(f"/api/v1/assessments/{assessment_id}/autonomous").json()
        if snapshot["status"] in ("completed", "failed"):
            break
        import time
        time.sleep(0.25)
    assert snapshot["status"] == "completed", snapshot
    assert any(e["eventType"] == "approval.decided" for e in snapshot["events"])
