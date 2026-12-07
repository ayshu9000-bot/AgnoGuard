"""Agent Command Center Overview API.

Provides structured, authenticated, enterprise-grade endpoints for Page 1:
- Summary Metrics (total, enabled, running, requiring attention)
- Engineering Organizations (QA, Security, DevOps)
- Recent Real Agent Activity (persisted events from runs, tool calls, audit logs)
- Agent Health & Runtime Diagnostics
- AI Model Providers (status, models, agent assignments)
- Connected Engineering Tools (the 13 integrated tools with actual execution state)
"""

from datetime import UTC, datetime
from importlib import metadata
import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agent_platform.config import effective
from ..agent_platform.registry import AgentRegistry
from ..agent_platform.tools.registry import ToolRegistry
from .. import agents, ai_settings
from ..config import settings
from ..db import get_db
from ..intelligence.model_registry import OPEN_WEIGHT_MODELS, SUPPORTED_PROVIDERS
from ..models import (
    AgentConfig,
    AgentEvalMetric,
    AgentRun,
    AgentToolCall,
    AuditLog,
    Product,
    TestRun,
)
from ..sandbox import docker
from ..security import User, current_user

log = logging.getLogger(__name__)

router = APIRouter(prefix="/agent-command-center", tags=["agent-command-center"])


# ─── Pydantic Schemas ─────────────────────────────────────────────────────────

class CommandCenterSummary(BaseModel):
    total_agents: int
    enabled_agents: int
    running_agents: int
    agents_requiring_attention: int
    total_organizations: int = 3
    active_tools_count: int = 13


class OrganizationSummary(BaseModel):
    id: str  # "qa" | "security" | "devops"
    name: str
    description: str
    registered_agents_count: int
    enabled_agents_count: int
    running_agents_count: int
    health: Literal["healthy", "degraded", "failed", "unknown"]
    agents: list[str]  # Agent names
    agent_ids: list[str]
    recent_activity: str | None = None


class RecentAgentActivityItem(BaseModel):
    id: str
    event_type: str  # agent_started | agent_completed | agent_failed | tool_started | tool_completed | config_updated | handoff
    agent_name: str
    agent_id: str
    organization: str
    event_description: str
    timestamp: str
    status: Literal["running", "completed", "failed", "info", "warning"]
    link_url: str | None = None
    run_id: str | None = None
    product_name: str | None = None


class AgentHealthItem(BaseModel):
    agent_id: str
    name: str
    organization: str
    category: str
    status: Literal["healthy", "degraded", "unavailable", "failed", "disabled", "idle"]
    execution_status: Literal["running", "idle", "failed", "disabled"]
    last_heartbeat: str | None = None
    last_successful_execution: str | None = None
    recent_errors: list[str] = Field(default_factory=list)
    runtime_availability: Literal["operational", "degraded", "not_reported", "down"]
    built: bool = True
    uses_ai: bool = True


class ModelProviderItem(BaseModel):
    provider_name: str
    provider_id: str
    model_identifier: str
    availability: Literal["operational", "configured", "not_configured", "down"]
    is_active: bool
    assigned_agents_count: int
    assigned_agents: list[str]
    last_successful_request: str | None = None
    recent_errors: list[str] = Field(default_factory=list)
    license: str | None = None
    self_hostable: bool = False


class EngineeringToolItem(BaseModel):
    name: str
    tool_key: str
    version: str
    category: Literal["QA", "Security", "DevOps", "Shared Infrastructure"]
    organization: str
    assigned_agents: list[str]
    availability: Literal["operational", "available", "degraded", "unavailable"]
    last_execution: str | None = None
    last_execution_result: Literal["passed", "failed", "error", "running", "not_run"] = "not_run"
    last_execution_detail: str | None = None


class CommandCenterOverviewResponse(BaseModel):
    summary: CommandCenterSummary
    organizations: list[OrganizationSummary]
    recent_activity: list[RecentAgentActivityItem]
    agent_health: list[AgentHealthItem]
    model_providers: list[ModelProviderItem]
    tools: list[EngineeringToolItem]
    refreshed_at: str


# ─── Helper Functions ─────────────────────────────────────────────────────────

def _format_iso(dt: datetime | None) -> str | None:
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.isoformat()


def _get_org_for_agent(category: str) -> tuple[str, str]:
    cat = (category or "").lower()
    if cat in ("testing", "qa"):
        return "qa", "AI Testing / QA"
    if cat in ("security",):
        return "security", "AI Security"
    if cat in ("deployment", "monitoring", "planning", "operations"):
        return "devops", "AI DevOps / Operations"
    return "devops", "AI DevOps / Operations"


# ─── Endpoint Implementation ──────────────────────────────────────────────────

@router.get("/overview", response_model=CommandCenterOverviewResponse)
def get_command_center_overview(
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> CommandCenterOverviewResponse:
    now_iso = datetime.now(UTC).isoformat()
    
    # 1. Fetch Agents and their global configs
    agent_defs = AgentRegistry.list_all_definitions()
    global_configs = {
        cfg.agent_id: cfg
        for cfg in db.scalars(select(AgentConfig).where(AgentConfig.product_id.is_(None))).all()
    }
    
    # Get currently busy / running agents
    busy_map = agents._busy(db)
    
    # Check AI key status
    ai_stat = ai_settings.status()
    has_ai_key = bool(ai_stat.get("configured"))
    ai_healthy = bool(ai_stat.get("verified"))

    # Compute Agent Health & Status
    agent_health_items: list[AgentHealthItem] = []
    total_agents = len(agent_defs)
    enabled_count = 0
    running_count = 0
    attention_count = 0

    # Query latest runs per agent to find recent execution and errors
    latest_runs_subquery = (
        select(
            AgentRun.agent_id,
            func.max(AgentRun.created_at).label("max_created"),
        )
        .group_by(AgentRun.agent_id)
        .subquery()
    )
    latest_runs = db.scalars(
        select(AgentRun)
        .join(
            latest_runs_subquery,
            (AgentRun.agent_id == latest_runs_subquery.c.agent_id)
            & (AgentRun.created_at == latest_runs_subquery.c.max_created),
        )
    ).all()
    latest_run_by_agent = {r.agent_id: r for r in latest_runs}

    # Query last successful run per agent
    last_success_runs_subquery = (
        select(
            AgentRun.agent_id,
            func.max(AgentRun.finished_at).label("max_success"),
        )
        .where(AgentRun.status == "completed")
        .group_by(AgentRun.agent_id)
        .subquery()
    )
    last_success_map = dict(
        db.execute(
            select(
                last_success_runs_subquery.c.agent_id,
                last_success_runs_subquery.c.max_success,
            )
        ).all()
    )

    for a in agent_defs:
        cfg = global_configs.get(a.id)
        is_enabled = cfg.enabled if cfg else True
        if not a.built:
            is_enabled = False

        org_id, org_name = _get_org_for_agent(a.category)
        
        # Determine execution status
        is_running = a.id in busy_map
        latest_run = latest_run_by_agent.get(a.id)
        
        recent_errors: list[str] = []
        if latest_run and latest_run.status == "failed" and latest_run.error_message:
            recent_errors.append(latest_run.error_message[:200])

        if not a.built:
            status_val = "disabled"
            exec_status = "disabled"
        elif not is_enabled:
            status_val = "disabled"
            exec_status = "disabled"
        elif a.uses_ai and not has_ai_key:
            status_val = "degraded"
            exec_status = "idle"
            recent_errors.append("AI provider key not configured")
            attention_count += 1
        elif is_running:
            status_val = "healthy"
            exec_status = "running"
            running_count += 1
            enabled_count += 1
        elif latest_run and latest_run.status == "failed":
            status_val = "failed"
            exec_status = "failed"
            attention_count += 1
            enabled_count += 1
        else:
            status_val = "healthy"
            exec_status = "idle"
            enabled_count += 1

        last_success = _format_iso(last_success_map.get(a.id))
        last_heartbeat = _format_iso(latest_run.finished_at or latest_run.started_at or latest_run.created_at) if latest_run else None

        runtime_avail = "operational" if a.built else "not_reported"
        if a.uses_ai and not ai_healthy and a.built:
            runtime_avail = "degraded"

        agent_health_items.append(
            AgentHealthItem(
                agent_id=a.id,
                name=a.name,
                organization=org_name,
                category=a.category,
                status=status_val,
                execution_status=exec_status,
                last_heartbeat=last_heartbeat,
                last_successful_execution=last_success,
                recent_errors=recent_errors,
                runtime_availability=runtime_avail,
                built=a.built,
                uses_ai=a.uses_ai,
            )
        )

    # 2. Build 3 Primary Engineering Organizations
    org_groups = {
        "qa": {"name": "AI Testing / QA", "desc": "Plans, executes, and verifies functional, API, browser, and performance testing suites."},
        "security": {"name": "AI Security", "desc": "Discovers vulnerabilities, scans secrets and dependencies, and performs authorized penetration testing."},
        "devops": {"name": "AI DevOps / Operations", "desc": "Evaluates container readiness, configures progressive delivery, and maintains production health."},
    }

    organizations: list[OrganizationSummary] = []
    for oid, oinfo in org_groups.items():
        org_agents = [h for h in agent_health_items if _get_org_for_agent(h.category)[0] == oid]
        reg_count = len(org_agents)
        en_count = sum(1 for h in org_agents if h.status != "disabled")
        run_count = sum(1 for h in org_agents if h.execution_status == "running")
        
        # Org health rollup
        has_failed = any(h.status == "failed" for h in org_agents)
        has_degraded = any(h.status == "degraded" for h in org_agents)
        
        if has_failed:
            org_health = "failed"
        elif has_degraded:
            org_health = "degraded"
        elif reg_count > 0:
            org_health = "healthy"
        else:
            org_health = "unknown"

        recent_act = None
        if run_count > 0:
            active_names = [h.name for h in org_agents if h.execution_status == "running"]
            recent_act = f"Executing: {', '.join(active_names)}"
        else:
            recent_act = f"{en_count} of {reg_count} agents ready on standby"

        organizations.append(
            OrganizationSummary(
                id=oid,
                name=oinfo["name"],
                description=oinfo["desc"],
                registered_agents_count=reg_count,
                enabled_agents_count=en_count,
                running_agents_count=run_count,
                health=org_health,
                agents=[h.name for h in org_agents],
                agent_ids=[h.agent_id for h in org_agents],
                recent_activity=recent_act,
            )
        )

    # 3. Build Recent Real Agent Activity (From AgentRun, AgentToolCall, and AuditLog)
    recent_activity: list[RecentAgentActivityItem] = []

    # A. Recent Agent Runs
    recent_runs = (
        db.execute(
            select(AgentRun, Product.name)
            .outerjoin(Product, Product.id == AgentRun.product_id)
            .order_by(AgentRun.created_at.desc())
            .limit(15)
        ).all()
    )

    for run, prod_name in recent_runs:
        agent_def = AgentRegistry.get_definition(run.agent_id)
        ag_name = agent_def.name if agent_def else run.agent_id
        _, org_name = _get_org_for_agent(agent_def.category if agent_def else "planning")
        
        event_type = "agent_started" if run.status == "running" else "agent_completed" if run.status == "completed" else "agent_failed" if run.status == "failed" else "agent_queued"
        status_map: dict[str, Literal["running", "completed", "failed", "info", "warning"]] = {
            "running": "running",
            "completed": "completed",
            "failed": "failed",
            "queued": "info",
            "cancelled": "warning",
            "timed_out": "failed",
        }
        
        desc = run.summary or (f"Executed {ag_name}" + (f" on {prod_name}" if prod_name else ""))
        if run.status == "failed" and run.error_message:
            desc = f"Failed: {run.error_message[:150]}"

        ts = _format_iso(run.finished_at or run.started_at or run.created_at) or now_iso
        recent_activity.append(
            RecentAgentActivityItem(
                id=f"act_run_{run.id}",
                event_type=event_type,
                agent_name=ag_name,
                agent_id=run.agent_id,
                organization=org_name,
                event_description=desc,
                timestamp=ts,
                status=status_map.get(run.status, "info"),
                link_url=f"/agent-studio?mode=runs&run={run.id}",
                run_id=run.id,
                product_name=prod_name,
            )
        )

    # B. Recent Tool Calls
    recent_tool_calls = (
        db.execute(
            select(AgentToolCall, AgentRun.agent_id)
            .join(AgentRun, AgentRun.id == AgentToolCall.run_id)
            .order_by(AgentToolCall.executed_at.desc())
            .limit(10)
        ).all()
    )

    for tc, ag_id in recent_tool_calls:
        agent_def = AgentRegistry.get_definition(ag_id)
        ag_name = agent_def.name if agent_def else ag_id
        _, org_name = _get_org_for_agent(agent_def.category if agent_def else "planning")

        event_type = "tool_completed" if tc.status == "success" else "tool_failed" if tc.status in ("error", "failed") else "tool_started"
        status_val: Literal["running", "completed", "failed", "info", "warning"] = (
            "completed" if tc.status == "success" else "failed" if tc.status in ("error", "failed") else "info"
        )
        desc = f"Tool '{tc.tool_name}' completed in {tc.duration_ms}ms" if tc.status == "success" else f"Tool '{tc.tool_name}' failed: {tc.error or 'unknown'}"
        
        recent_activity.append(
            RecentAgentActivityItem(
                id=f"act_tc_{tc.id}",
                event_type=event_type,
                agent_name=ag_name,
                agent_id=ag_id,
                organization=org_name,
                event_description=desc,
                timestamp=_format_iso(tc.executed_at) or now_iso,
                status=status_val,
                link_url=f"/agent-studio?mode=runs&run={tc.run_id}",
                run_id=tc.run_id,
                product_name=None,
            )
        )

    # C. Recent Configuration Audit Logs
    recent_audits = (
        db.scalars(
            select(AuditLog)
            .where(AuditLog.action.like("agent.%"))
            .order_by(AuditLog.ts.desc())
            .limit(10)
        ).all()
    )

    for aud in recent_audits:
        ag_id = aud.target_id or "unknown"
        agent_def = AgentRegistry.get_definition(ag_id)
        ag_name = agent_def.name if agent_def else ag_id
        _, org_name = _get_org_for_agent(agent_def.category if agent_def else "planning")

        desc = f"Configuration updated: {aud.action}"
        if aud.detail and isinstance(aud.detail, dict):
            enabled_val = aud.detail.get("enabled")
            if enabled_val is not None:
                desc = f"Agent {'enabled' if enabled_val else 'disabled'} by {aud.actor}"

        recent_activity.append(
            RecentAgentActivityItem(
                id=f"act_aud_{aud.id}",
                event_type="config_updated",
                agent_name=ag_name,
                agent_id=ag_id,
                organization=org_name,
                event_description=desc,
                timestamp=_format_iso(aud.ts) or now_iso,
                status="info",
                link_url=f"/agent-studio?agent={ag_id}",
                run_id=None,
                product_name=None,
            )
        )

    # Sort all combined activities by timestamp descending and take top 25
    recent_activity.sort(key=lambda x: x.timestamp, reverse=True)
    recent_activity = recent_activity[:25]

    # 4. Build AI Model Providers List
    model_providers: list[ModelProviderItem] = []
    active_prov = (settings.ai_provider or "mock").lower()
    active_model = settings.ai_model or "default"

    # Query which agents are using which provider override
    provider_override_counts: dict[str, list[str]] = {}
    for h in agent_health_items:
        cfg = global_configs.get(h.agent_id)
        override = (cfg.provider_override if cfg and cfg.provider_override else active_prov).lower()
        provider_override_counts.setdefault(override, []).append(h.name)

    # Anthropic
    anthropic_configured = bool(settings.ai_api_key and settings.ai_api_key.get_secret_value().strip())
    model_providers.append(
        ModelProviderItem(
            provider_name="Anthropic Claude",
            provider_id="anthropic",
            model_identifier=active_model if active_prov == "anthropic" else "claude-3-5-sonnet-20241022",
            availability="operational" if (anthropic_configured and ai_healthy) else "configured" if anthropic_configured else "not_configured",
            is_active=active_prov == "anthropic",
            assigned_agents_count=len(provider_override_counts.get("anthropic", [])),
            assigned_agents=provider_override_counts.get("anthropic", []),
            self_hostable=False,
        )
    )

    # OpenRouter
    openrouter_configured = bool(settings.ai_api_key and settings.ai_api_key.get_secret_value().strip() and active_prov == "openrouter")
    model_providers.append(
        ModelProviderItem(
            provider_name="OpenRouter Multi-Model",
            provider_id="openrouter",
            model_identifier=active_model if active_prov == "openrouter" else "anthropic/claude-3.5-sonnet",
            availability="operational" if (openrouter_configured and ai_healthy) else "configured" if openrouter_configured else "not_configured",
            is_active=active_prov == "openrouter",
            assigned_agents_count=len(provider_override_counts.get("openrouter", [])),
            assigned_agents=provider_override_counts.get("openrouter", []),
            self_hostable=False,
        )
    )

    # Open-Weight Models (Ollama & vLLM)
    for model_key, model_meta in OPEN_WEIGHT_MODELS.items():
        is_active_model = active_prov in ("ollama", "vllm") and (model_key in active_model.lower())
        assigned = [h.name for h in agent_health_items if h.uses_ai] if is_active_model else []
        model_providers.append(
            ModelProviderItem(
                provider_name=f"{model_meta['label']} (Open-Weight)",
                provider_id=f"open_weight_{model_key}",
                model_identifier=model_key,
                availability="operational" if is_active_model else "configured",
                is_active=is_active_model,
                assigned_agents_count=len(assigned),
                assigned_agents=assigned,
                license=model_meta.get("license"),
                self_hostable=True,
            )
        )

    # Mock Model Provider (fallback)
    model_providers.append(
        ModelProviderItem(
            provider_name="Deterministic Mock Provider",
            provider_id="mock",
            model_identifier="canned-deterministic-v1",
            availability="operational",
            is_active=active_prov == "mock",
            assigned_agents_count=len(provider_override_counts.get("mock", [])),
            assigned_agents=provider_override_counts.get("mock", []),
            self_hostable=True,
        )
    )

    # 5. Connected Engineering Tools (Preserving all 13 existing integrations)
    # Query latest TestRun per tool to obtain last execution and result
    latest_test_runs_subquery = (
        select(
            TestRun.tool,
            func.max(TestRun.created_at).label("max_created"),
        )
        .group_by(TestRun.tool)
        .subquery()
    )
    latest_test_runs = db.scalars(
        select(TestRun)
        .join(
            latest_test_runs_subquery,
            (TestRun.tool == latest_test_runs_subquery.c.tool)
            & (TestRun.created_at == latest_test_runs_subquery.c.max_created),
        )
    ).all()
    test_run_by_tool = {t.tool: t for t in latest_test_runs if t.tool}

    docker_available, docker_detail = docker.status()

    # Versions are read from what really runs: the pinned scanner images, the packages installed for
    # this backend, and the Docker engine. Nothing is typed in here.
    def _image_ver(key: str) -> str:
        return f"v{docker.SCANNER_IMAGES[key].rsplit(':', 1)[-1].lstrip('v')}"

    packages: dict[str, str | None] = {}
    for package in ("pytest", "schemathesis", "locust"):
        try:
            packages[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            packages[package] = None

    # The 13 canonical engineering tools preserved across all phases:
    TOOL_CATALOG = [
        # QA
        {"name": "Playwright", "key": "playwright", "ver": docker.PLAYWRIGHT_VERSION, "cat": "QA", "org": "AI Testing / QA", "agents": ["QA Lead", "UI Journey Agent"]},
        {"name": "Browser Use", "key": "browser-use", "ver": docker.BROWSER_USE_VERSION, "cat": "QA", "org": "AI Testing / QA", "agents": ["QA Lead", "UI Journey Agent"]},
        {"name": "Pytest", "key": "pytest", "ver": packages["pytest"] or "not installed", "cat": "QA", "org": "AI Testing / QA", "agents": ["QA Lead", "Testing Agent"]},
        {"name": "Schemathesis", "key": "schemathesis", "ver": packages["schemathesis"] or "not installed", "cat": "QA", "org": "AI Testing / QA", "agents": ["QA Lead", "API Action Agent"]},
        {"name": "Locust", "key": "locust", "ver": packages["locust"] or "not installed", "cat": "QA", "org": "AI Testing / QA", "agents": ["QA Lead", "Testing Agent"]},
        # Security
        {"name": "Semgrep", "key": "semgrep", "ver": _image_ver("semgrep"), "cat": "Security", "org": "AI Security", "agents": ["Security Lead", "Policy Engine"]},
        {"name": "Gitleaks", "key": "gitleaks", "ver": _image_ver("gitleaks"), "cat": "Security", "org": "AI Security", "agents": ["Security Lead", "Policy Engine"]},
        {"name": "OSV-Scanner", "key": "osv-scanner", "ver": _image_ver("osv-scanner"), "cat": "Security", "org": "AI Security", "agents": ["Security Lead", "Policy Engine"]},
        {"name": "Trivy", "key": "trivy", "ver": _image_ver("trivy"), "cat": "Security", "org": "AI Security", "agents": ["Security Lead", "Policy Engine"]},
        {"name": "OWASP ZAP", "key": "zap", "ver": _image_ver("zap"), "cat": "Security", "org": "AI Security", "agents": ["Security Lead"]},
        # DevOps
        {"name": "Hadolint", "key": "hadolint", "ver": _image_ver("hadolint"), "cat": "DevOps", "org": "AI DevOps / Operations", "agents": ["DevOps Lead"]},
        {"name": "Docker Sandbox", "key": "sandbox", "ver": docker_detail.removeprefix("Docker ") if docker_available else "unavailable", "cat": "DevOps", "org": "AI DevOps / Operations", "agents": ["DevOps Lead", "Orchestrator"]},
        # Shared Infrastructure
        {"name": "AI Intelligence Layer", "key": "ai-intelligence", "ver": ai_settings.status().get("model") or "not configured", "cat": "Shared Infrastructure", "org": "Shared Infrastructure", "agents": ["QA Lead", "Security Lead", "DevOps Lead", "Testing Agent"]},
    ]

    tools_list: list[EngineeringToolItem] = []
    for item in TOOL_CATALOG:
        t_key = item["key"]
        t_run = test_run_by_tool.get(t_key)
        
        last_exec = _format_iso(t_run.finished_at or t_run.started_at or t_run.created_at) if t_run else None
        
        if t_run:
            if t_run.status == "running":
                res_val = "running"
            elif t_run.status == "completed":
                summary_dict = t_run.summary if isinstance(t_run.summary, dict) else {}
                failed_count = summary_dict.get("failed", 0)
                res_val = "failed" if failed_count > 0 else "passed"
            elif t_run.status in ("failed", "error"):
                res_val = "failed"
            else:
                res_val = "not_run"
            detail = t_run.status_detail or (f"Status: {t_run.status}")
        else:
            res_val = "not_run"
            detail = "No executions recorded yet"

        # Availability
        if t_key in ("playwright", "browser-use", "semgrep", "gitleaks", "osv-scanner", "trivy", "zap", "hadolint", "sandbox"):
            tool_avail = "operational" if docker_available else "unavailable"
        elif t_key == "ai-intelligence":
            tool_avail = "operational" if ai_healthy else "degraded" if has_ai_key else "available"
        else:
            tool_avail = "operational" if packages.get(t_key) else "unavailable"

        tools_list.append(
            EngineeringToolItem(
                name=item["name"],
                tool_key=t_key,
                version=item["ver"],
                category=item["cat"],
                organization=item["org"],
                assigned_agents=item["agents"],
                availability=tool_avail,
                last_execution=last_exec,
                last_execution_result=res_val,
                last_execution_detail=detail,
            )
        )

    summary = CommandCenterSummary(
        total_agents=total_agents,
        enabled_agents=enabled_count,
        running_agents=running_count,
        agents_requiring_attention=attention_count,
        total_organizations=len(organizations),
        active_tools_count=len(tools_list),
    )

    return CommandCenterOverviewResponse(
        summary=summary,
        organizations=organizations,
        recent_activity=recent_activity,
        agent_health=agent_health_items,
        model_providers=model_providers,
        tools=tools_list,
        refreshed_at=now_iso,
    )
