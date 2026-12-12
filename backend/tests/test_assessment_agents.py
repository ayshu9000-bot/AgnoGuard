"""Agent inventory for an assessment: every registered agent, only the chosen ones run, real statuses,
and the exact configuration version each one was planned with."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.jobs import runner
from app.models import Product
from app.orchestration.autonomous import _infer_domains

from .conftest import make_zip, wait_ready

APP = {
    "app.py": "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/health')\ndef health():\n    return {'ok': True}\n",
    "requirements.txt": "fastapi==0.115.0\n",
    "Dockerfile": "FROM python:3.12-slim\n",
}


@pytest.fixture(autouse=True)
def _worker(client):  # noqa: ARG001  (the app, and so the database, must exist first)
    if not runner.alive():
        runner.start()
    yield


def _product(client: TestClient) -> str:
    r = client.post(
        "/api/v1/products/zip",
        data={"name": "Agents App", "environment": "development", "riskTier": "tier_3", "checks": "security", "ownerEmail": "qa@agnoguard.local"},
        files={"file": ("a.zip", make_zip(APP), "application/zip")},
    )
    assert r.status_code == 201, r.text
    assert wait_ready(client, r.json()["id"])["status"] == "ready"
    return r.json()["id"]


def _wait_done(client: TestClient, assessment_id: str) -> dict:
    for _ in range(240):
        snap = client.get(f"/api/v1/assessments/{assessment_id}/autonomous").json()
        if snap["status"] in ("completed", "failed", "cancelled"):
            return snap
        time.sleep(0.25)
    raise AssertionError("assessment did not finish")


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("Identify security vulnerabilities", ["security"]),
        ("Perform complete QA testing", ["qa"]),
        ("Test all API endpoints", ["qa"]),
        ("Assess whether the application is ready for deployment", ["devops"]),
        ("Conduct a complete QA and Security assessment", ["qa", "security"]),
        ("Conduct complete product assessment and verify deployment readiness", ["qa", "security", "devops"]),
        ("Rebuild the guide", ["qa", "security", "devops"]),  # names no domain: "ui" inside "guide" does not count
    ],
)
def test_domains_follow_the_request(prompt: str, expected: list[str]):
    assert _infer_domains(prompt, Product(target_environment="development"))[0] == expected


def test_inventory_lists_every_agent_and_only_selected_ones_run(client: TestClient):
    product_id = _product(client)
    registered = {a["id"] for a in client.get("/api/v1/agents?scope=all").json()["items"]}

    started = client.post(f"/api/v1/products/{product_id}/assessments/autonomous", json={"task_prompt": "Identify security vulnerabilities"}).json()
    assessment_id = started["assessmentId"]
    selected = {a["agentId"] for a in started["plan"]["selectedAgents"]}
    assert "security-lead" in selected and "qa-lead" not in selected and "devops-lead" not in selected
    assert all(a["configVersion"] and a["promptVersion"] for a in started["plan"]["selectedAgents"])

    before = client.get(f"/api/v1/assessments/{assessment_id}/agents").json()
    assert {i["id"] for i in before["items"]} == registered  # the whole registry, not just the plan
    by_id = {i["id"]: i for i in before["items"]}
    assert by_id["security-lead"]["status"] == "selected"
    assert by_id["qa-lead"]["status"] in ("not_selected", "disabled")
    assert before["counts"]["executed"] == 0

    assert client.post(f"/api/v1/assessments/{assessment_id}/autonomous/approve", json={"approval_id": started["approvalId"], "decision": "approved"}).status_code == 200
    snap = _wait_done(client, assessment_id)
    assert snap["status"] == "completed", snap

    after = {i["id"]: i for i in client.get(f"/api/v1/assessments/{assessment_id}/agents").json()["items"]}
    assert after["security-lead"]["status"] == "completed" and after["security-lead"]["executed"]
    assert after["evidence-auditor"]["status"] == "completed"
    assert after["qa-lead"]["executed"] is False and after["devops-lead"]["executed"] is False
    types = {(e["eventType"], e["agentId"]) for e in snap["events"]}
    assert ("agent.started", "security-lead") in types
    assert ("agent.skipped", "qa-lead") in types and ("agent.skipped", "devops-lead") in types
    assert ("agent.started", "qa-lead") not in types
    assert any(e["eventType"] == "tool.executed" and e["agentId"] == "security-lead" for e in snap["events"])
    assert any("Not assessed" in r for r in snap["results"]["reasons"])


def test_scanners_that_could_not_run_are_never_a_pass():
    """No Docker: the security tool is blocked. Its checks are not passes, and the verdict is not PASS."""
    from unittest.mock import patch

    from app.orchestration.graph import master_evidence_auditor_node, master_governance_node
    from app.orchestration.state import create_initial_engineering_state
    from app.orchestration.subgraphs.security_subgraph import security_execute_node, security_plan_node
    from app.testing.adapters.base import AdapterOutcome, ResultData
    from app.testing.adapters.security_adapter import SecurityAdapter

    state = create_initial_engineering_state(workflow_run_id="wf_blocked", assessment_id="asm_blocked", product_id="prd_0123456789ab", owner_id="u")
    state["check_states"] = security_plan_node(state)["check_states"]
    blocked = AdapterOutcome("blocked", "security", "bundle-1", "Docker isn't running", results=[ResultData("Scanners", "blocked", description="Security scanners run in Docker.")])
    with patch.object(SecurityAdapter, "run", return_value=blocked):
        out = security_execute_node(state)
    assert all(c.outcome == "not-run" for c in out["check_states"].values())
    assert not out["findings"]

    state["check_states"] = out["check_states"]
    state["metadata"].update(master_evidence_auditor_node(state)["metadata"])
    gov = master_governance_node(state)
    assert gov["governance_verdict"] == "inconclusive"
    assert any("blocked, or incomplete" in r for r in gov["governance_reasons"])


def test_the_planned_version_is_kept_after_the_prompt_changes(client: TestClient):
    product_id = _product(client)
    started = client.post(f"/api/v1/products/{product_id}/assessments/autonomous", json={"task_prompt": "Identify security vulnerabilities"}).json()
    planned = next(a for a in started["plan"]["selectedAgents"] if a["agentId"] == "security-lead")

    cfg = client.get("/api/v1/agents/security-lead/config").json()
    body = {
        "enabled": cfg["enabled"], "provider_override": cfg["provider_override"], "model_override": cfg["model_override"],
        "temperature": cfg["temperature"], "max_tokens": cfg["max_tokens"], "timeout_s": cfg["timeout_s"],
        "parameters": {**cfg["parameters"], "system_prompt": "A new prompt " + str(time.time())},
    }  # fmt: skip
    assert client.put("/api/v1/agents/security-lead/config", json=body).status_code == 200

    versions = client.get("/api/v1/agents/security-lead/versions").json()["items"]
    assert versions[0]["version"] > planned["configVersion"]
    old = client.get(f"/api/v1/agents/security-lead/versions/{planned['configVersion']}").json()
    assert old["promptVersion"] == planned["promptVersion"]
    assert old["snapshot"]["system_prompt"] != body["parameters"]["system_prompt"]
    client.post(f"/api/v1/assessments/{started['assessmentId']}/autonomous/cancel")


def test_an_agent_whose_model_calls_all_failed_is_not_shown_as_plainly_completed(client: TestClient):
    """The tools ran but the AI did not: say so, with the reason, instead of a green "completed"."""
    from app.db import SessionLocal
    from app.orchestration.events import emit_event

    product_id = _product(client)
    started = client.post(f"/api/v1/products/{product_id}/assessments/autonomous", json={"task_prompt": "Identify security vulnerabilities"}).json()
    aid = started["assessmentId"]
    with SessionLocal() as db:
        emit_event(db, assessment_id=aid, event_type="agent.started", status="running", agent_id="security-lead")
        emit_event(db, assessment_id=aid, event_type="model.invoked", status="failed", severity="error", agent_id="security-lead", details={"error": "No usage credit"})
        emit_event(db, assessment_id=aid, event_type="security_execution_completed", agent_id="security-lead", details={"passed": 3, "failed": 1, "blocked": 2})
        emit_event(db, assessment_id=aid, event_type="agent.completed", status="completed", agent_id="security-lead")
        emit_event(db, assessment_id=aid, event_type="agent.started", status="running", agent_id="evidence-auditor")
        emit_event(db, assessment_id=aid, event_type="agent.completed", status="completed", agent_id="evidence-auditor")
        db.commit()

    by_id = {i["id"]: i for i in client.get(f"/api/v1/assessments/{aid}/agents").json()["items"]}
    lead = by_id["security-lead"]
    assert lead["status"] == "completed_no_ai" and lead["aiConnected"] is False and "No usage credit" in lead["aiError"]
    assert lead["checks"] == {"passed": 3, "failed": 1, "blocked": 2} and lead["usesAi"] is True
    assert by_id["evidence-auditor"]["usesAi"] is False  # fixed rules: the UI says "No AI", not "Default"
    # An agent that never calls a model is simply completed.
    assert by_id["evidence-auditor"]["status"] == "completed" and by_id["evidence-auditor"]["aiConnected"] is None
