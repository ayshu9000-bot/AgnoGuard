"""Test Suite for Agent Command Center Overview API."""

import pytest
from app.db import SessionLocal, init_db
from app.api.agent_command_center import get_command_center_overview
from app.security import User


@pytest.fixture(scope="module", autouse=True)
def setup_database():
    init_db()


def test_command_center_overview_structure():
    admin_user = User(id="usr_test_admin", display_name="Test Admin", roles=["admin"])
    
    with SessionLocal() as db:
        response = get_command_center_overview(db=db, user=admin_user)
        
        # 1. Summary Cards
        summary = response.summary
        assert summary.total_agents >= 11
        assert summary.total_organizations == 3
        assert summary.active_tools_count == 13
        assert summary.enabled_agents >= 1
        assert summary.running_agents >= 0
        assert summary.agents_requiring_attention >= 0

        # 2. Engineering Organizations
        orgs = response.organizations
        assert len(orgs) == 3
        org_ids = {o.id for o in orgs}
        assert org_ids == {"qa", "security", "devops"}
        for o in orgs:
            assert o.name
            assert o.description
            assert o.registered_agents_count > 0
            assert o.health in ("healthy", "degraded", "failed", "unknown")

        # 3. Agent Health
        health_list = response.agent_health
        assert len(health_list) >= 11
        for h in health_list:
            assert h.agent_id
            assert h.name
            assert h.organization in ("AI Testing / QA", "AI Security", "AI DevOps / Operations")
            assert h.status in ("healthy", "degraded", "unavailable", "failed", "disabled", "idle")
            assert h.execution_status in ("running", "idle", "failed", "disabled")

        # 4. Model Providers
        providers = response.model_providers
        assert len(providers) >= 4
        prov_names = [p.provider_name for p in providers]
        assert any("Anthropic" in name for name in prov_names)
        assert any("OpenRouter" in name for name in prov_names)
        assert any("Mock" in name for name in prov_names)

        # 5. Connected Engineering Tools (13 tools preserved)
        tools = response.tools
        assert len(tools) == 13
        tool_keys = {t.tool_key for t in tools}
        expected_keys = {
            "playwright",
            "browser-use",
            "pytest",
            "schemathesis",
            "locust",
            "semgrep",
            "gitleaks",
            "osv-scanner",
            "trivy",
            "zap",
            "hadolint",
            "sandbox",
            "ai-intelligence",
        }
        assert tool_keys == expected_keys
        
        # Categories check
        categories = {t.category for t in tools}
        assert categories == {"QA", "Security", "DevOps", "Shared Infrastructure"}

        # 6. Refreshed timestamp
        assert response.refreshed_at is not None
