"""Agent configuration: saved, validated, admin-only, and really applied when an agent runs."""

from dataclasses import dataclass

import pytest
from pydantic import BaseModel, SecretStr

from app import ai_settings
from app.agent_platform import runtime as runtime_module
from app.agent_platform.config import AgentSettings, effective, resolve_model
from app.agent_platform.interface import AgentBase, AgentDefinition, AgentOutput
from app.agent_platform.registry import AgentRegistry
from app.config import settings
from app.db import SessionLocal
from app.models import AgentConfig, AgentRun, utcnow

from .conftest import signed_in
from .test_workflows import _product

URL = "/api/v1/agents/testing-agent/config"
BODY = {"enabled": True, "provider_override": "anthropic", "model_override": "claude-x", "temperature": 0.4, "max_tokens": 1024, "timeout_s": 60}


def _wipe_configs():
    with SessionLocal() as db:
        for row in db.query(AgentConfig).all():
            db.delete(row)
        db.commit()


@pytest.fixture(autouse=True)
def clean_configs():
    _wipe_configs()  # other test files save configs too; start from nothing
    yield
    _wipe_configs()


# ── The API ──────────────────────────────────────────────────────────────────
def test_defaults_before_anything_is_saved(client):
    r = client.get(URL)
    assert r.status_code == 200
    body = r.json()
    assert body["saved"] is False and body["enabled"] is True and body["max_tokens"] == 2048 and body["timeout_s"] == 120.0
    assert body["provider_override"] is None and body["model_override"] is None and body["temperature"] is None


def test_save_and_reload_persists_every_field(client):
    saved = client.put(URL, json=BODY)
    assert saved.status_code == 200, saved.text
    assert saved.json()["status"] == "ok" and saved.json()["saved"] is True
    again = client.get(URL).json()  # a fresh read from the database
    assert (again["provider_override"], again["model_override"], again["temperature"], again["max_tokens"], again["timeout_s"]) == ("anthropic", "claude-x", 0.4, 1024, 60.0)
    assert again["saved"] is True and again["updated_at"]


def test_save_again_updates_the_same_row_and_a_blank_model_means_default(client):
    client.put(URL, json={"model_override": "claude-x"})
    client.put(URL, json={"model_override": "   ", "enabled": False})
    with SessionLocal() as db:
        rows = db.query(AgentConfig).filter(AgentConfig.agent_id == "testing-agent", AgentConfig.product_id.is_(None)).all()
    assert len(rows) == 1 and rows[0].model_override is None and rows[0].enabled is False


def test_only_admins_can_read_or_change_it(app_client, client):
    assert app_client.get(URL).status_code == 401 and app_client.put(URL, json={}).status_code == 401  # signed out
    tester, viewer = signed_in(client, "tester"), signed_in(client, "viewer")
    assert tester.get(URL).status_code == 403 and tester.put(URL, json={"enabled": False}).status_code == 403
    assert viewer.get(URL).status_code == 403 and viewer.put(URL, json={"enabled": False}).status_code == 403
    assert client.get(URL).json()["saved"] is False  # nothing was saved by the refused calls


@pytest.mark.parametrize(
    "bad",
    [{"provider_override": "someone-else"}, {"temperature": 3}, {"temperature": -1}, {"max_tokens": 100}, {"max_tokens": 99999}, {"timeout_s": 1}, {"model_override": "x" * 151}],
)
def test_invalid_values_are_refused_and_nothing_is_saved(client, bad):
    assert client.put(URL, json=bad).status_code == 422
    assert client.get(URL).json()["saved"] is False


def test_unknown_agent_and_unknown_product_are_404(client):
    assert client.get("/api/v1/agents/no-such-agent/config").status_code == 404
    assert client.put("/api/v1/agents/no-such-agent/config", json={}).status_code == 404
    assert client.get(URL + "?product_id=prd_000000000000").status_code == 404


def test_the_saved_time_carries_its_timezone_so_it_is_not_shifted_in_the_browser(client):
    from datetime import datetime  # noqa: PLC0415

    saved = client.put(URL, json={"model_override": "m"}).json()
    stamp = datetime.fromisoformat(saved["updated_at"])
    assert stamp.tzinfo is not None  # a time without a zone is read as local time: "saved 6 hours ago" in India
    assert (datetime.now(stamp.tzinfo) - stamp).total_seconds() < 60
    assert datetime.fromisoformat(client.get(URL).json()["updated_at"]).tzinfo is not None


def test_the_response_never_carries_a_secret(client, monkeypatch):
    key = "sk-test-must-not-appear-1234567890"
    monkeypatch.setattr(settings, "ai_api_key", SecretStr(key))
    client.put(URL, json={"model_override": "m"})
    response = client.get(URL)
    assert key not in response.text
    # No secret-named fields. (The system prompt may use the word: "secrets" is a scan setting.)
    names, pending = [], [response.json()]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            names += [k.lower() for k in value]
            pending += value.values()
        elif isinstance(value, list):
            pending += value
    assert not [n for n in names if "api_key" in n or "apikey" in n or "secret" in n]


def test_a_product_can_have_its_own_configuration(client):
    pid, _ = _product(client, "api")
    scoped = URL + f"?product_id={pid}"
    client.put(URL, json={"max_tokens": 2000})
    client.put(scoped, json={"max_tokens": 4000})
    assert client.get(URL).json()["max_tokens"] == 2000 and client.get(scoped).json()["max_tokens"] == 4000
    client.delete(f"/api/v1/products/{pid}")


def test_a_change_is_audited(client):
    client.put(URL, json={"enabled": False})
    with SessionLocal() as db:
        from app.models import AuditLog  # noqa: PLC0415

        found = db.query(AuditLog).filter(AuditLog.action == "agent.config").count()
    assert found >= 1


def test_turning_an_agent_off_shows_in_the_registry_list(client):
    def row():
        return next(a for a in client.get("/api/v1/agents").json()["items"] if a["id"] == "testing-agent")

    client.put(URL, json={"enabled": False})
    assert (row()["state"], row()["lastEvent"]) == ("disabled", "Turned off")
    client.put(URL, json={"enabled": True})
    assert row()["state"] != "disabled" or row()["lastEvent"] != "Turned off"


# ── Applied when an agent runs ───────────────────────────────────────────────
def test_a_disabled_agent_cannot_be_started(client):
    client.put(URL, json={"enabled": False})
    r = client.post("/api/v1/agents/testing-agent/runs", json={"params": {"request": "check it"}})
    assert r.status_code == 409 and "disabled" in r.json()["detail"]
    client.put(URL, json={"enabled": True})
    assert client.post("/api/v1/agents/testing-agent/runs", json={"params": {"request": "check it"}}).status_code == 202


def test_settings_resolve_product_then_global_then_defaults(client):
    pid, _ = _product(client, "api")
    with SessionLocal() as db:
        assert effective(db, "testing-agent", pid) == AgentSettings()
        db.add(AgentConfig(agent_id="testing-agent", product_id=None, max_tokens=3000, updated_by="t"))
        db.commit()
        assert effective(db, "testing-agent", pid).max_tokens == 3000  # the global one applies (it never matched before)
        db.add(AgentConfig(agent_id="testing-agent", product_id=pid, max_tokens=5000, enabled=False, updated_by="t"))
        db.commit()
        mine = effective(db, "testing-agent", pid)
        assert (mine.max_tokens, mine.enabled) == (5000, False)
        assert effective(db, "testing-agent", None).max_tokens == 3000
    client.delete(f"/api/v1/products/{pid}")


def test_model_resolution():
    assert resolve_model(AgentSettings(model="m1"), "agent-default") == "m1"
    assert resolve_model(AgentSettings(), "agent-default") == "agent-default"
    assert resolve_model(AgentSettings(), None) == ai_settings.get_model()
    other = "anthropic" if ai_settings.get_provider() != "anthropic" else "openrouter"
    assert resolve_model(AgentSettings(provider=other), None) == ai_settings.DEFAULT_MODELS[other]


class _Out(BaseModel):
    ok: bool = True


@dataclass
class _Seen:
    inp: object = None
    provider: object = None


def test_a_run_uses_the_saved_settings(client, monkeypatch):
    seen = _Seen()

    class Probe(AgentBase):
        definition = AgentDefinition(id="config-probe", name="Probe", category="testing", summary="x", rule="x", built=True, uses_ai=True)

        def input_schema(self):
            return _Out

        def output_schema(self):
            return _Out

        def run(self, ctx, tools, model, inp):
            seen.inp = inp
            return AgentOutput(status="completed", result={"ok": True}, summary="done")

    AgentRegistry.register(Probe())
    monkeypatch.setattr(runtime_module.ModelProviderFactory, "get_provider", staticmethod(lambda provider_name=None, api_key=None: seen.__setattr__("provider", provider_name) or object()))
    with SessionLocal() as db:
        db.add(AgentConfig(agent_id="config-probe", product_id=None, provider_override="anthropic", model_override="claude-z", temperature=0.7, max_tokens=900, timeout_s=33.0, updated_by="t"))
        run = AgentRun(agent_id="config-probe", input_payload={}, owner_id="t", status="queued")
        db.add(run)
        db.commit()
        run_id = run.id
    runtime_module.AgentRuntime.execute_run(run_id)
    inp = seen.inp
    assert (inp.model, inp.temperature, inp.max_tokens, inp.timeout_s) == ("claude-z", 0.7, 900, 33.0)
    assert seen.provider == "anthropic"
    with SessionLocal() as db:
        assert db.get(AgentRun, run_id).status == "completed"


def test_a_queued_run_of_an_agent_disabled_since_fails_clearly(client):
    with SessionLocal() as db:
        db.add(AgentConfig(agent_id="testing-agent", product_id=None, enabled=False, updated_by="t"))
        run = AgentRun(agent_id="testing-agent", input_payload={}, owner_id="t", status="queued")
        db.add(run)
        db.commit()
        run_id = run.id
    runtime_module.AgentRuntime.execute_run(run_id)
    with SessionLocal() as db:
        row = db.get(AgentRun, run_id)
        assert row.status == "failed" and row.error_code == "DISABLED" and row.finished_at is not None


def test_planned_agent_cannot_be_enabled(client, planned_agent):
    r = client.put(f"/api/v1/agents/{planned_agent}/config", json={"enabled": True})
    assert r.status_code == 400
    assert "planned" in r.json()["detail"].lower()


def test_critical_agent_cannot_be_disabled_during_active_workflow_and_audit_logged(client):
    from app.models import AgentWorkflowRun, Assessment, AuditLog

    pid, asmt_id = _product(client, "api")
    with SessionLocal() as db:
        wf = AgentWorkflowRun(assessment_id=asmt_id, product_id=pid, mode="autonomous", status="running", owner_id="t")
        db.add(wf)
        db.commit()
        wf_id = wf.id

    r = client.put("/api/v1/agents/orchestrator-agent/config", json={"enabled": False})
    assert r.status_code == 409
    assert "active workflow" in r.json()["detail"].lower()

    with SessionLocal() as db:
        blocked = db.query(AuditLog).filter(AuditLog.action == "agent.config.blocked", AuditLog.target_id == "orchestrator-agent").first()
        assert blocked is not None
        db.get(AgentWorkflowRun, wf_id).status = "completed"
        db.commit()

    # Once active workflow completes, disabling succeeds and records status transition in AuditLog
    ok = client.put("/api/v1/agents/orchestrator-agent/config", json={"enabled": False})
    assert ok.status_code == 200
    with SessionLocal() as db:
        changed = db.query(AuditLog).filter(AuditLog.action == "agent.config", AuditLog.target_id == "orchestrator-agent").order_by(AuditLog.ts.desc()).first()
        assert changed is not None
        assert changed.detail.get("previous_enabled") is True
        assert changed.detail.get("enabled") is False

    # Re-enable so cleanup is tidy
    assert client.put("/api/v1/agents/orchestrator-agent/config", json={"enabled": True}).status_code == 200
    client.delete(f"/api/v1/products/{pid}")
