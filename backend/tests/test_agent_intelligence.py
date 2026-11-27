"""Tests for Advanced AI Agent Intelligence, Dynamic Orchestrator, Multi-Agent Collaboration, and Persistent Project Memory."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal, init_db


@pytest.fixture(autouse=True)
def setup_db():
    init_db()
from app.memory import (
    cosine_similarity,
    generate_embedding,
    index_architecture_memory,
    index_assessment_memory,
    retrieve_agent_context,
    search_project_memory,
    store_memory_document,
)
from app.models import (
    AgentConfig,
    AgentWorkflowRun,
    Assessment,
    Product,
    ProjectMemoryDocument,
    TestResult,
    User,
    WorkflowApproval,
    utcnow,
)
from app.orchestration import approvals as approval_service
from app.orchestration import autonomous
from app.orchestration.checkpoints import get_checkpointer
from app.orchestration.collaboration import (
    MAX_DELEGATION_HOPS,
    detect_cross_organization_conflicts,
    evaluate_cross_agent_collaboration,
    validate_agent_results,
)
from app.orchestration.schemas.state_schemas import (
    CheckStateRecord,
    CollaborationHandoffRecord,
    EvidenceProvenanceRecord,
    FindingRecord,
    SandboxStateRecord,
)
from app.orchestration.state import create_initial_engineering_state
from .conftest import wait_ready


def _make_zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


# ── 1. Dynamic Task Planning & Natural Language Decomposition ─────────────────


def test_natural_language_task_planning_and_decomposition():
    with SessionLocal() as db:
        prod = Product(
            id="prd_test_planner",
            organization_id="org_default",
            name="Bank Payment API",
            environment="staging",
            status="ready",
            source_type="zip",
            source_root="/tmp",
            owner_id="usr_admin",
            discovery={
                "languages": ["Python"],
                "frameworks": ["FastAPI"],
                "api_specs": [{"path": "openapi.json", "routes": ["/pay", "/balance"]}],
            },
        )
        db.merge(prod)
        db.commit()

        # Prompt A: Focused API testing
        plan_api = autonomous.build_execution_plan(db, prod, "Test all API endpoints and verify schemas")
        assert "qa" in plan_api["domains"]
        assert any("api" in t["tools"] or "schemathesis" in t["tools"] for t in plan_api["tasks"])
        assert any("API" in t["reasoning"] for t in plan_api["tasks"] if t.get("reasoning"))

        # Prompt B: Offensive security & pentest (triggers approval gate)
        plan_sec = autonomous.build_execution_plan(db, prod, "Perform authorized penetration testing and scan for secrets")
        assert "security" in plan_sec["domains"]
        assert plan_sec["needsApproval"] is True
        assert any(t["taskId"] == "tsk_sec_dast" for t in plan_sec["tasks"])

        # Prompt C: Comprehensive verification
        plan_all = autonomous.build_execution_plan(db, prod, "Conduct complete product assessment and verify deployment readiness")
        assert len(plan_all["domains"]) >= 3
        assert len(plan_all["tasks"]) >= 5
        # Verify topological dependency ordering
        task_ids = {t["taskId"] for t in plan_all["tasks"]}
        for t in plan_all["tasks"]:
            for dep in t["dependsOn"]:
                assert dep in task_ids, f"Dependency {dep} must exist in task list"
        # Verify evidence audit and governance always run last
        assert plan_all["tasks"][-1]["taskId"] == "tsk_governance"
        assert plan_all["tasks"][-2]["taskId"] == "tsk_evidence_audit"


# ── 2. Dynamic Agent Selection & Approved Tool Guardrails ────────────────────


def test_dynamic_agent_selection_and_tool_guardrails():
    with SessionLocal() as db:
        prod = Product(
            id="prd_test_agents",
            organization_id="org_default",
            name="Microservice Gateway",
            status="ready",
            source_type="zip",
            owner_id="usr_admin",
        )
        db.merge(prod)
        db.commit()

        plan = autonomous.build_execution_plan(db, prod, "Assess security and QA quality")
        selected = plan["selectedAgents"]
        agent_ids = {a["agentId"] for a in selected}

        # Must include lead and governance agents
        assert "orchestrator-agent" in agent_ids
        assert "evidence-auditor" in agent_ids
        assert "policy-engine" in agent_ids

        # Ensure tool whitelist guardrail: no arbitrary shell execution
        for a in selected:
            for tool in a["tools"]:
                assert not any(bad in tool.lower() for bad in ["bash", "sh", "eval", "exec", "cmd.exe"])
                assert tool in {
                    "discovery", "filesystem_tool", "pytest", "schemathesis", "playwright",
                    "locust", "semgrep", "gitleaks", "osv-scanner", "trivy", "hadolint",
                    "owasp-zap", "docker-sandbox", "deployment-ops", "evidence_auditor", "policy_engine", "release_passport"
                } or "tool" in tool


# ── 3. Agent Collaboration, Conflict Detection & Bounded Delegation ───────────


def test_agent_collaboration_handoffs_and_conflict_detection():
    # 1. Test result validation
    invalid_state = create_initial_engineering_state("run_test_1", "ass_1", "prd_1", "usr_1")
    invalid_state["check_states"]["chk_bad"] = CheckStateRecord(
        check_execution_id="",  # missing id
        capability="api",
        subgraph="qa",
        status="done",
        outcome=None,  # missing outcome when done
    )
    issues = validate_agent_results(invalid_state)
    assert len(issues) >= 2

    # 2. Test semantic conflict detection (QA passed API vs Security critical injection)
    conflict_state = create_initial_engineering_state("run_test_2", "ass_2", "prd_2", "usr_1")
    conflict_state["check_states"]["chk_qa_api"] = CheckStateRecord(
        check_execution_id="chk_qa_api_1",
        capability="api",
        subgraph="qa",
        status="done",
        outcome="passed",
    )
    conflict_state["findings"] = [
        FindingRecord(
            finding_id="fnd_sec_sqli",
            source="semgrep",
            severity="critical",
            title="Critical SQL Injection in API user endpoint",
            description="User input concatenated into query string",
            fingerprint="fp_sqli_123",
        )
    ]
    conflicts = detect_cross_organization_conflicts(conflict_state)
    assert len(conflicts) == 1
    assert "Conflict Detected" in conflicts[0].trigger_reason
    assert conflicts[0].source_organization == "security"
    assert conflicts[0].target_organization == "qa"

    # 3. Test bounded delegation (max 5 hops)
    state_max_hop = create_initial_engineering_state("run_test_3", "ass_3", "prd_3", "usr_1")
    state_max_hop["collaboration_handoffs"] = [
        CollaborationHandoffRecord(
            handoff_id=f"hnd_{i}",
            correlation_id="corr_test",
            source_organization="qa",
            target_organization="security",
            trigger_reason=f"Hop {i}",
            handoff_counter=5,
            status="completed",
        )
        for i in range(MAX_DELEGATION_HOPS)
    ]
    # Further delegation must be halted to prevent infinite loops
    handoffs = evaluate_cross_agent_collaboration(state_max_hop)
    assert len(handoffs) == 0


# ── 4. Persistent Project Memory, Embedding RAG & Tenant Isolation ────────────


def test_persistent_project_memory_and_rag():
    with SessionLocal() as db:
        org_a = "org_tenant_alpha"
        org_b = "org_tenant_beta"
        proj_1 = "prd_proj_one"
        proj_2 = "prd_proj_two"

        # 1. Ingest architecture and guidelines into Org A / Proj 1
        doc1 = store_memory_document(
            db=db,
            organization_id=org_a,
            project_id=proj_1,
            doc_type="architecture",
            title="FastAPI Microservice Architecture",
            content="The service uses JWT authentication with Bearer tokens, PostgreSQL database, and Redis caching for payments.",
            source_ref="file:docs/arch.md",
            metadata={"framework": "FastAPI", "db": "PostgreSQL"},
        )
        assert doc1.id.startswith("mem_")
        assert len(doc1.embedding_vector) == 384

        # Ingest approved finding
        doc2 = store_memory_document(
            db=db,
            organization_id=org_a,
            project_id=proj_1,
            doc_type="approved_finding",
            title="Mitigated SSRF in Webhook Delivery",
            content="Webhook URL validation now enforces an internal IP private subnet filter blocking 169.254.169.254 and localhost.",
            source_ref="finding:fnd_ssrf_01",
        )

        # Ingest unrelated memory into Org B / Proj 2
        doc_b = store_memory_document(
            db=db,
            organization_id=org_b,
            project_id=proj_2,
            doc_type="architecture",
            title="Tenant Beta Kubernetes Setup",
            content="Kubernetes cluster setup with ingress-nginx and cert-manager.",
        )

        # 2. Semantic Search on Proj 1
        results = search_project_memory(
            db=db,
            organization_id=org_a,
            project_id=proj_1,
            query="How does authentication and token validation work?",
            top_k=2,
        )
        assert len(results) >= 1
        assert "JWT authentication" in results[0].content
        assert results[0].similarity_score > 0.1

        # 3. Verify Tenant Isolation: Org B user cannot search Org A memories
        user_b = User(id="usr_b", organization_id=org_b, email="user@beta.local", name="Beta User", role="tester", password_hash="x")
        unauthorized_results = search_project_memory(
            db=db,
            organization_id=org_a,
            project_id=proj_1,
            query="JWT authentication",
            requesting_user=user_b,
        )
        assert unauthorized_results == [], "Cross-tenant memory access must fail closed"

        # 4. Agent Context Retrieval
        xml_context = retrieve_agent_context(
            db=db,
            organization_id=org_a,
            project_id=proj_1,
            task_prompt="Verify API authentication security",
            top_k=2,
        )
        assert "<project_memory_context>" in xml_context
        assert "FastAPI Microservice Architecture" in xml_context


# ── 5. Workflow Persistence, Checkpointer & Approval Resume ───────────────────


def test_workflow_persistence_and_approval_resume():
    # 1. Verify LangGraph Checkpointer
    checkpointer = get_checkpointer()
    assert checkpointer is not None

    with SessionLocal() as db:
        prod = Product(
            id="prd_checkpointer_test",
            organization_id="org_default",
            name="E-Commerce Store",
            status="ready",
            source_type="zip",
            owner_id="usr_admin",
        )
        db.merge(prod)
        asmt = Assessment(
            id="asm_chk_01",
            product_id=prod.id,
            checks=["security"],
            owner_email="admin@example.com",
            owner_id="usr_admin",
        )
        db.merge(asmt)
        run = AgentWorkflowRun(
            id="run_chk_01",
            assessment_id=asmt.id,
            product_id=prod.id,
            status="paused",
            mode="langgraph",
            owner_id="usr_admin",
        )
        db.merge(run)
        db.commit()

        # Create approval request
        approval = approval_service.request_approval(
            db=db,
            run_id="run_chk_01",
            action="dast_penetration_test",
            subject={"targetUrl": "http://127.0.0.1:8000"},
            actor_id="usr_admin",
        )
        assert approval.decision == "pending"
        assert approval.params_hash is not None

        # Decide approval
        decided = approval_service.decide_approval(
            db=db,
            approval_id=approval.id,
            decision="approved",
            actor_id="usr_admin",
        )
        assert decided.decision == "approved"

        # Replay protection: deciding again must fail
        with pytest.raises(ValueError):
            approval_service.decide_approval(db, approval.id, "approved", "usr_admin")


# ── 6. End-to-End Orchestrator Intelligence Acceptance Test ───────────────────


def test_real_product_assessment_orchestrator_intelligence(client: TestClient):
    # 1. Upload sample project
    resp = client.post(
        "/api/v1/products/zip",
        data={
            "name": "Auth Gateway Service",
            "environment": "staging",
            "riskTier": "tier_2",
            "checks": "security,api",
            "ownerEmail": "lead@agnoguard.local",
        },
        files={
            "file": (
                "auth-gateway.zip",
                _make_zip({
                    "app.py": "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/login')\ndef login(): return {'token': 'secret'}\n",
                    "requirements.txt": "fastapi==0.115.0\nuvicorn==0.30.0\n",
                    "Dockerfile": "FROM python:3.12-slim\nWORKDIR /app\nCOPY . .\n",
                }),
                "application/zip",
            )
        },
    )
    assert resp.status_code == 201, resp.text
    product_id = resp.json()["id"]
    wait_ready(client, product_id)

    # 2. Natural language task input to Master Orchestrator
    plan_res = client.post(
        f"/api/v1/products/{product_id}/assessments/autonomous",
        json={"task_prompt": "Perform complete QA testing and identify security vulnerabilities"},
    )
    assert plan_res.status_code == 201, plan_res.text
    assessment_data = plan_res.json()
    assessment_id = assessment_data["assessmentId"]
    plan = assessment_data["plan"]

    # Verify Orchestrator understanding & structured plan
    assert "qa" in plan["domains"]
    assert "security" in plan["domains"]
    assert len(plan["tasks"]) >= 4
    assert len(plan["selectedAgents"]) >= 3
    assert plan.get("reasoningSummary") is not None

    # Verify project memory was indexed during intake
    with SessionLocal() as db:
        memories = search_project_memory(
            db=db,
            organization_id="org_default",
            project_id=product_id,
            query="FastAPI login token",
        )
        assert len(memories) >= 1
        assert "Architecture" in memories[0].title

    # 3. Approve and begin autonomous execution
    appr_id = assessment_data["approvalId"]
    appr_res = client.post(
        f"/api/v1/assessments/{assessment_id}/autonomous/approve",
        json={"approval_id": appr_id, "decision": "approved"},
    )
    assert appr_res.status_code == 200

    # 4. Check assessment state transitioned to queued or running
    snap = client.get(f"/api/v1/assessments/{assessment_id}/autonomous").json()
    assert snap["status"] in ("queued", "running")
