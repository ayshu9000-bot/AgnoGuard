"""Tests for Agent Creation, Templates, Versioning, Rollback, Playground, and Audit Logs."""

from .conftest import signed_in


def test_templates_and_credential_refs(client):
    tpl = client.get("/api/v1/agent-templates")
    assert tpl.status_code == 200
    assert tpl.json()["total"] >= 3

    refs = client.get("/api/v1/credential-refs")
    assert refs.status_code == 200
    body = refs.text.lower()
    assert "sk-" not in body


def test_custom_agent_lifecycle_versioning_rollback_and_playground(client, monkeypatch):
    from types import SimpleNamespace
    from app.agent_platform import runtime as runtime_module

    class _FakeModel:
        def complete(self, prompt, **kwargs):
            return SimpleNamespace(content="Schema drift check passed.", provider="mock", model="mock-v1", prompt_tokens=12, completion_tokens=8, cost_usd=0.0)

    monkeypatch.setattr(runtime_module.ModelProviderFactory, "get_provider", staticmethod(lambda provider_name=None, api_key=None: _FakeModel()))
    payload = {
        "name": "API Contract Guard",
        "description": "Checks OpenAPI contract drift.",
        "organization": "qa",
        "role": "Unit, Integration and API",
        "category": "testing",
        "provider": "mock",
        "temperature": 0.2,
        "max_tokens": 1024,
        "credential_ref": "AGNOGUARD_AI_API_KEY",
        "purpose": "Detect breaking schema changes.",
        "responsibilities": ["Compare endpoints", "Report missing fields"],
        "tasks": ["Inspect OpenAPI spec"],
        "expected_outcomes": ["Structured drift summary"],
        "system_prompt": "v1 prompt: Check API schema.",
        "assigned_tools": ["filesystem_tool", "schemathesis"],
        "execution_scope": "read_only",
        "read_access": True,
        "write_access": False,
        "restrictions": ["Read-only access"],
        "requires_approval": True,
        "development_status": "In Development",
        "enabled": False,
        "change_note": "Initial draft",
    }

    # 1. Create
    created = client.post("/api/v1/custom-agents", json=payload)
    assert created.status_code == 201, created.text
    agent = created.json()
    agent_id = agent["id"]
    assert agent["current_version"] == 1
    assert agent["runtime_status"] == "Disabled"

    # 2. Update -> v2
    payload["system_prompt"] = "v2 prompt: Strict schema check."
    payload["change_note"] = "Tightened prompt"
    updated = client.put(f"/api/v1/custom-agents/{agent_id}", json=payload)
    assert updated.status_code == 200
    assert updated.json()["current_version"] == 2
    assert updated.json()["system_prompt"] == "v2 prompt: Strict schema check."

    # 3. Versions list
    vers = client.get(f"/api/v1/custom-agents/{agent_id}/versions").json()
    assert vers["total"] == 2

    # 4. Rollback to v1 -> creates v3 with v1 prompt
    rb = client.post(f"/api/v1/custom-agents/{agent_id}/rollback/1")
    assert rb.status_code == 200
    assert rb.json()["current_version"] == 3
    assert rb.json()["system_prompt"] == "v1 prompt: Check API schema."

    # 5. Playground test run (real AgentRuntime execution)
    pg = client.post(f"/api/v1/custom-agents/{agent_id}/playground", json={"prompt": "Check /items endpoint"})
    assert pg.status_code == 200, pg.text
    assert pg.json()["status"] == "completed"
    assert pg.json()["run_id"].startswith("agr_")

    # 6. Publish
    pub = client.post(f"/api/v1/custom-agents/{agent_id}/publish")
    assert pub.status_code == 200
    assert pub.json()["published"] is True
    assert pub.json()["enabled"] is True
    assert pub.json()["runtime_status"] == "Enabled"

    # 7. Audit logs contain create, update, rollback, playground, publish
    logs = client.get(f"/api/v1/audit-logs?target_id={agent_id}").json()
    actions = {item["action"] for item in logs["items"]}
    assert {"agent.create", "agent.update", "agent.rollback", "agent.publish"}.issubset(actions)


def test_planned_custom_agent_cannot_be_enabled_or_run_and_viewer_is_forbidden(client):
    viewer = signed_in(client, "viewer")
    assert viewer.post("/api/v1/custom-agents", json={"name": "Viewer Agent"}).status_code == 403

    r = client.post("/api/v1/custom-agents", json={"name": "Future Agent", "development_status": "Planned", "enabled": True})
    assert r.status_code == 400

    created = client.post("/api/v1/custom-agents", json={"name": "Future Agent", "development_status": "Planned", "enabled": False})
    assert created.status_code == 201
    aid = created.json()["id"]
    assert client.post(f"/api/v1/custom-agents/{aid}/playground", json={"prompt": "hi"}).status_code == 400
    assert client.post(f"/api/v1/custom-agents/{aid}/publish").status_code == 400
