"""Evaluation & integration tests for LangGraph RetryPolicy, LangSmith opt-in tracing, and Procedural Memory."""

from __future__ import annotations

from types import SimpleNamespace

from app.api.assistant import AssistantChatIn, assistant_chat
from app.config import settings
from app.db import SessionLocal, init_db
from app.memory.project_memory import index_procedural_fix_memory, search_project_memory
from app.models import Organization, Product
from app.observability.model_calls import model_call
from app.orchestration.graph import build_master_graph


def test_langgraph_master_compiles_with_retry_policy() -> None:
    graph = build_master_graph()
    assert graph is not None


def test_langsmith_tracing_off_by_default_and_safe() -> None:
    assert settings.langsmith_tracing is False
    with model_call("mock", "mock-model", system="test") as call:
        call.usage(input_tokens=10, output_tokens=5)


def test_assistant_offline_anti_hallucination_and_procedural_memory(monkeypatch) -> None:
    init_db()
    monkeypatch.setattr("app.ai_settings.get_api_key", lambda: None)

    with SessionLocal() as db:
        org = Organization(id="org_evaltest01", name="Eval Org", slug="eval-org")
        if db.get(Organization, org.id) is None:
            db.add(org)
            db.commit()
        prod = Product(
            id="prd_evaltest01",
            organization_id=org.id,
            name="eval-app",
            source_type="zip",
            status="ready",
            owner_id="usr_eval01",
        )
        if db.get(Product, prod.id) is None:
            db.add(prod)
            db.commit()

        doc = index_procedural_fix_memory(
            db,
            prod,
            "Bind Docker app to 0.0.0.0",
            ["Listen on 0.0.0.0 instead of 127.0.0.1 inside Dockerfile"],
            source_ref="Dockerfile",
        )
        assert doc.doc_type == "procedural_fix"
        hits = search_project_memory(db, org.id, prod.id, "Dockerfile 0.0.0.0", top_k=3)
        assert any(h.document_id == doc.id for h in hits)

        res = assistant_chat(
            AssistantChatIn(message="Why did it fail?", productId=prod.id),
            db=db,
            user=SimpleNamespace(id="usr_eval01", role="admin"),
        )
        assert res["llmConnected"] is False
        assert "LLM Not Connected" in res["reply"]
        assert len(res["suggestions"]) == 3
