"""The agent list: built agents vs planned (AWS-inspired) ones, honest states, what's working now."""

from app import agents, ai_settings

from .conftest import signed_in

BUILT = {
    "orchestrator-agent", "qa-lead", "security-lead", "devops-lead", "evidence-auditor", "mobile-ui", "mobile-security",
    "testing-agent", "ui-journeys", "failure-explainer", "api-actions", "policy-engine", "threat-modelling", "ai-security",
    "reachability", "recon-agent", "sqli-agent", "xss-agent", "idor-agent", "validator-agent",
}


def _by_id(client):
    items = client.get("/api/v1/agents").json()["items"]
    return {a["id"]: a for a in items}


def test_every_built_agent_is_listed(client):
    got = _by_id(client)
    assert BUILT <= set(got)
    assert all(got[i]["built"] is True for i in BUILT)


def test_a_planned_agent_is_shown_but_never_runnable(client, planned_agent):
    a = _by_id(client)[planned_agent]
    assert (a["built"], a["state"], a["lastEvent"]) == (False, "disabled", "Planned")


def test_every_agent_states_its_rule_and_ai_never_decides(client):
    for a in _by_id(client).values():
        assert a["rule"] and a["summary"]
    got = _by_id(client)
    assert got["policy-engine"]["usesAi"] is False  # fixed code decides
    assert "No AI" in got["policy-engine"]["rule"]


def test_ai_agents_need_a_key_and_fixed_ones_dont(client, monkeypatch):
    monkeypatch.setattr(ai_settings, "status", lambda: {"configured": False})
    got = _by_id(client)
    for i in ("testing-agent", "ui-journeys", "failure-explainer"):
        assert (got[i]["state"], got[i]["lastEvent"]) == ("disabled", "Needs an AI key")
    assert got["policy-engine"]["state"] == "idle"

    monkeypatch.setattr(ai_settings, "status", lambda: {"configured": True})
    got = _by_id(client)
    assert all(got[i]["state"] == "idle" for i in BUILT)


def test_a_working_agent_shows_what_it_is_doing(client, monkeypatch):
    from app.db import SessionLocal
    from app.models import TestPlan

    from .test_reports import _product

    monkeypatch.setattr(ai_settings, "status", lambda: {"configured": True})
    pid = _product(client, "api", None)
    with SessionLocal() as db:
        plan = TestPlan(product_id=pid, request="x", status="drafting", owner_id="test")
        db.add(plan)
        db.commit()
        plan_id = plan.id
    a = _by_id(client)["testing-agent"]
    assert (a["state"], a["currentObjective"], a["productName"]) == ("running", "Planning tests", "Report target")
    with SessionLocal() as db:
        db.get(TestPlan, plan_id).status = "done"
        db.commit()
    assert _by_id(client)["testing-agent"]["state"] == "idle"
    client.delete(f"/api/v1/products/{pid}")


def test_the_list_needs_sign_in_and_is_the_same_for_everyone(app_client, client):
    assert app_client.get("/api/v1/agents").status_code == 401
    viewer = signed_in(client, "viewer")
    assert {a["id"] for a in viewer.get("/api/v1/agents").json()["items"]} >= BUILT


def test_ids_are_unique():
    ids = [a.id for a in agents.AGENTS]
    assert len(ids) == len(set(ids))
