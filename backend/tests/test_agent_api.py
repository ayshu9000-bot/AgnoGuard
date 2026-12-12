"""Integration and API tests for Agent Platform endpoints and lifecycle."""

import pytest
from app.agent_platform.agents.testing_agent import TestingAgent
from app.agent_platform.context import ExecutionContext
from app.agent_platform.interface import AgentInput
from app.agent_platform.models.base import ModelProvider, ModelResponse
from app.agent_platform.registry import AgentRegistry
from app.agent_platform.runtime import AgentRuntime
from app.agent_platform.tools.base import ToolResult
from app.agent_platform.tools.executor import ToolExecutor
from app.agent_platform.tools.registry import ToolRegistry
from app.api.agents import AgentConfigUpdate, AgentRunTrigger, get_agent_config, list_tools, set_agent_config, trigger_agent_run
from app.db import SessionLocal, init_db
from app.models import AgentConfig, AgentRun, Product, utcnow
from app.security import User as SecurityUser
from fastapi import HTTPException


@pytest.fixture(scope="session", autouse=True)
def setup_database():
    init_db()


class MockModelProvider(ModelProvider):
    provider_name = "mock"

    def generate(self, model: str, messages: list, temperature: float = 0.0, max_tokens: int = 2048, timeout_s: float = 60.0, tools: list = None) -> ModelResponse:
        return ModelResponse(
            content='{"summary": "Mock plan", "items": [{"capability": "api", "title": "Check API", "why": "Spec present"}], "not_planned": []}',
            model="mock-model",
            provider="mock",
            prompt_tokens=42,
            completion_tokens=24,
            total_cost_usd=0.0001,
        )


@pytest.fixture(autouse=True)
def ensure_testing_agent():
    AgentRegistry.register(TestingAgent())
    yield
    with SessionLocal() as db:  # this file saves a global config: leave nothing behind for other files
        for row in db.query(AgentConfig).all():
            db.delete(row)
        db.commit()


def test_list_tools_catalog():
    res = list_tools(_=None)
    assert "items" in res
    names = [t["name"] for t in res["items"]]
    assert "filesystem_tool" in names


def test_agent_config_get_and_set():
    admin_user = SecurityUser(id="admin_1", display_name="Admin", roles=["admin"])
    with SessionLocal() as db:
        # 1. Default config
        cfg = get_agent_config(agent_id="testing-agent", product_id=None, db=db, _=admin_user)
        assert cfg["enabled"] is True

        # 2. Update config
        update_in = AgentConfigUpdate(enabled=True, max_tokens=4096, model_override="anthropic/claude-3-opus")
        set_res = set_agent_config(agent_id="testing-agent", input_cfg=update_in, product_id=None, db=db, user=admin_user)
        assert set_res["status"] == "ok"

        # 3. Verify update reflected
        updated_cfg = get_agent_config(agent_id="testing-agent", product_id=None, db=db, _=admin_user)
        assert updated_cfg["max_tokens"] == 4096
        assert updated_cfg["model_override"] == "anthropic/claude-3-opus"


def test_planned_agent_cannot_be_triggered(planned_agent):
    tester = SecurityUser(id="tester_1", display_name="Tester", roles=["tester"])
    with SessionLocal() as db:
        with pytest.raises(HTTPException) as exc_info:
            trigger_agent_run(
                agent_id=planned_agent,
                req=AgentRunTrigger(params={"issue": "vuln"}),
                db=db,
                user=tester,
            )
        assert exc_info.value.status_code == 400
        assert "planned and cannot run" in str(exc_info.value.detail)


def test_trigger_agent_run_lifecycle_and_idempotency(tmp_path):
    tester = SecurityUser(id="tester_1", display_name="Tester", roles=["tester"])

    with SessionLocal() as db:
        # Seed product
        p = Product(name="Test Product", source_type="zip", owner_id=tester.id, source_root=str(tmp_path))
        db.add(p)
        db.commit()
        product_id = p.id

        # 1. Trigger run with Idempotency Key
        res1 = trigger_agent_run(
            agent_id="testing-agent",
            req=AgentRunTrigger(product_id=product_id, params={"request": "Generate API tests"}),
            idempotency_key="unique-test-key-99",
            db=db,
            user=tester,
        )
        assert res1["status"] == "queued"
        run_id = res1["run_id"]

        # 2. Duplicate trigger with same Idempotency Key returns existing run
        res2 = trigger_agent_run(
            agent_id="testing-agent",
            req=AgentRunTrigger(product_id=product_id, params={"request": "Generate API tests"}),
            idempotency_key="unique-test-key-99",
            db=db,
            user=tester,
        )
        assert res2["run_id"] == run_id
        assert res2.get("idempotent") is True

        # 3. Execute the run via AgentRuntime directly with mock model
        run_row = db.get(AgentRun, run_id)
        assert run_row.status == "queued"

    # Test pure agent run with mock model
    agent = AgentRegistry.get("testing-agent")
    ctx = ExecutionContext(run_id=run_id, product_id=product_id, assessment_id=None, owner_id=tester.id, product_root=tmp_path)
    tools = ToolExecutor(record_calls=False)
    mock_model = MockModelProvider()

    inp = AgentInput(agent_id="testing-agent", run_id=run_id, product_id=product_id, params={"request": "Generate API tests"})
    output = agent.run(ctx=ctx, tools=tools, model=mock_model, inp=inp)
    assert output.status == "completed"
    assert output.prompt_tokens == 42
    assert output.result["summary"] == "Mock plan"
    assert len(output.result["items"]) == 1
    assert output.result["items"][0]["capability"] == "api"
