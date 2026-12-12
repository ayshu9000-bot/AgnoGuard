"""Agent Management REST API: Templates, Custom Agent Wizard, Versioning, Rollback, Playground & Audit Logs.

Reuses AgentRegistry, AgentRuntime, ToolRegistry, AgentConfig, and AuditLog.
Never exposes API keys or secret values.
"""

import re
import secrets
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import ai_settings, audit
from ..agent_platform.agents.dynamic_agent import DynamicCustomAgent
from ..agent_platform.models.factory import ModelProviderFactory
from ..agent_platform.registry import AgentRegistry
from ..agent_platform.runtime import AgentRuntime
from ..agent_platform.tools.registry import ToolRegistry
from ..config import settings
from ..db import get_db
from ..models import AgentConfig, AgentRun, AgentToolCall, AgentVersion, AuditLog, CustomAgent, Product, ProductSetting, utcnow
from ..security import User, current_user, require_admin
from ..testing.redact import redact

router = APIRouter(tags=["agent-management"])

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")

AGENT_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "tpl-qa-reviewer",
        "name": "QA Test Reviewer",
        "description": "Reviews test coverage, flaky endpoints, and regression risks.",
        "organization": "qa",
        "role": "Test Planning and Coverage",
        "category": "testing",
        "system_prompt": "Analyze test coverage and failing assertions. Recommend missing edge-case tests without altering release verdicts.",
        "purpose": "Identify gaps in API, UI, and unit test coverage.",
        "responsibilities": ["Inspect test results", "Recommend edge cases", "Summarize regressions"],
        "tasks": ["Review failed test runs", "Check OpenAPI coverage"],
        "expected_outcomes": ["Prioritized list of missing test cases"],
        "assigned_tools": ["filesystem_tool"],
        "execution_scope": "read_only",
        "read_access": True,
        "write_access": False,
        "requires_approval": True,
    },
    {
        "id": "tpl-security-triage",
        "name": "Security Triage Specialist",
        "description": "Correlates SAST, SCA, and secret scan findings with remediation guidance.",
        "organization": "security",
        "role": "SAST, SCA and Secrets",
        "category": "security",
        "system_prompt": "Review security scanner findings, classify CWE impact, and propose minimal remediation patches. Never disable policy gates.",
        "purpose": "Triage and prioritize security vulnerabilities.",
        "responsibilities": ["Correlate findings", "Assess exploitability context", "Propose fixes"],
        "tasks": ["Group duplicate findings", "Draft remediation steps"],
        "expected_outcomes": ["Actionable remediation checklist"],
        "assigned_tools": ["filesystem_tool"],
        "execution_scope": "read_only",
        "read_access": True,
        "write_access": False,
        "requires_approval": True,
    },
    {
        "id": "tpl-devops-readiness",
        "name": "DevOps Readiness Reviewer",
        "description": "Evaluates container configuration, health probes, and rollout safety.",
        "organization": "devops",
        "role": "Release and Deployment",
        "category": "deployment",
        "system_prompt": "Review Dockerfile, health probes, and deployment configuration. Flag missing readiness checks. Never trigger production deployments.",
        "purpose": "Validate pre-deployment operational readiness.",
        "responsibilities": ["Check health endpoints", "Verify container hygiene", "Identify rollout risks"],
        "tasks": ["Inspect Dockerfile and Compose configs", "Verify rollback readiness"],
        "expected_outcomes": ["Deployment readiness checklist"],
        "assigned_tools": ["filesystem_tool"],
        "execution_scope": "read_only",
        "read_access": True,
        "write_access": False,
        "requires_approval": True,
    },
]


# ─── Pydantic Schemas ─────────────────────────────────────────────────────────

class CustomAgentIn(BaseModel):
    id: str | None = Field(default=None, max_length=64)
    name: str = Field(..., min_length=2, max_length=120)
    description: str = Field(default="", max_length=2000)
    organization: Literal["qa", "security", "devops"] = "qa"
    role: str = Field(default="", max_length=120)
    category: Literal["planning", "testing", "security", "deployment", "monitoring"] = "testing"

    provider: str | None = Field(default=None, max_length=60)
    model: str | None = Field(default=None, max_length=150)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=2048, ge=128, le=8192)
    credential_ref: str | None = Field(default=None, max_length=120)

    purpose: str = Field(default="", max_length=2000)
    responsibilities: list[str] = Field(default_factory=list, max_length=20)
    tasks: list[str] = Field(default_factory=list, max_length=20)
    expected_outcomes: list[str] = Field(default_factory=list, max_length=20)
    system_prompt: str = Field(default="", max_length=16000)

    assigned_tools: list[str] = Field(default_factory=list, max_length=20)
    execution_scope: Literal["read_only", "sandbox", "restricted"] = "read_only"
    read_access: bool = True
    write_access: bool = False
    restrictions: list[str] = Field(default_factory=list, max_length=20)
    requires_approval: bool = True

    input_schema_spec: dict[str, Any] = Field(default_factory=dict)
    output_schema_spec: dict[str, Any] = Field(default_factory=dict)

    timeout_s: float = Field(default=120.0, ge=5.0, le=900.0)
    max_retries: int = Field(default=1, ge=0, le=5)
    token_budget: int = Field(default=8192, ge=256, le=100000)
    max_concurrent_runs: int = Field(default=2, ge=1, le=10)
    context_config: dict[str, Any] = Field(default_factory=dict)
    workflow_assignments: dict[str, Any] = Field(default_factory=dict)

    development_status: Literal["Planned", "In Development", "Implemented", "Testing", "Verified"] = "In Development"
    enabled: bool = False
    published: bool = False
    template_id: str | None = Field(default=None, max_length=64)
    change_note: str = Field(default="", max_length=300)


class PlaygroundRunIn(BaseModel):
    prompt: str = Field(default="", max_length=4000)
    product_id: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if len(slug) < 3:
        slug = f"agent-{secrets.token_hex(3)}"
    return slug[:60]


def _snapshot(row: CustomAgent) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "organization": row.organization,
        "role": row.role,
        "category": row.category,
        "provider": row.provider,
        "model": row.model,
        "temperature": row.temperature,
        "max_tokens": row.max_tokens,
        "credential_ref": row.credential_ref,
        "purpose": row.purpose,
        "responsibilities": list(row.responsibilities or []),
        "tasks": list(row.tasks or []),
        "expected_outcomes": list(row.expected_outcomes or []),
        "system_prompt": row.system_prompt,
        "assigned_tools": list(row.assigned_tools or []),
        "execution_scope": row.execution_scope,
        "read_access": row.read_access,
        "write_access": row.write_access,
        "restrictions": list(row.restrictions or []),
        "requires_approval": row.requires_approval,
        "input_schema_spec": dict(row.input_schema_spec or {}),
        "output_schema_spec": dict(row.output_schema_spec or {}),
        "timeout_s": row.timeout_s,
        "max_retries": row.max_retries,
        "token_budget": row.token_budget,
        "max_concurrent_runs": row.max_concurrent_runs,
        "context_config": dict(row.context_config or {}),
        "workflow_assignments": dict(row.workflow_assignments or {}),
        "development_status": row.development_status,
        "enabled": row.enabled,
        "published": row.published,
        "current_version": row.current_version,
        "template_id": row.template_id,
    }


def _to_out(row: CustomAgent) -> dict[str, Any]:
    runtime_status = (
        "Unavailable"
        if row.development_status == "Planned"
        else "Enabled"
        if row.enabled
        else "Disabled"
    )
    return {
        **_snapshot(row),
        "runtime_status": runtime_status,
        "created_by": row.created_by,
        "updated_by": row.updated_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _register_dynamic(row: CustomAgent) -> None:
    if row.development_status == "Planned":
        return
    dyn = DynamicCustomAgent(
        agent_id=row.id,
        name=row.name,
        category=row.category,
        summary=row.description or row.purpose,
        rule="; ".join(row.restrictions or []) or "Enforces assigned tools and permissions.",
        system_prompt=row.system_prompt,
        assigned_tools=list(row.assigned_tools or []),
        execution_scope=row.execution_scope,
        read_access=row.read_access,
        write_access=row.write_access,
        requires_approval=row.requires_approval,
        built=True,
        default_provider=row.provider,
        default_model=row.model,
        temperature=row.temperature,
        max_tokens=row.max_tokens,
    )
    AgentRegistry.register(dyn)


def _sync_agent_config(db: Session, row: CustomAgent, user_id: str) -> None:
    cfg = db.scalars(select(AgentConfig).where(AgentConfig.agent_id == row.id, AgentConfig.product_id.is_(None))).first()
    if cfg is None:
        cfg = AgentConfig(agent_id=row.id, product_id=None, updated_by=user_id)
        db.add(cfg)
    cfg.enabled = row.enabled
    cfg.provider_override = row.provider if row.provider in ("anthropic", "openrouter", "ollama") else None
    cfg.model_override = row.model
    cfg.temperature = row.temperature
    cfg.max_tokens = row.max_tokens
    cfg.timeout_s = row.timeout_s
    cfg.updated_by = user_id


def _validate_tools(assigned: list[str]) -> None:
    known_tools = {d.name for d in ToolRegistry.list_definitions()} | {
        "playwright", "browser-use", "pytest", "schemathesis", "locust",
        "semgrep", "gitleaks", "osv-scanner", "trivy", "zap", "hadolint", "sandbox", "ai-intelligence",
    }
    unknown = [t for t in assigned if t not in known_tools]
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown tools: {', '.join(unknown)}")


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.get("/agent-templates")
def list_agent_templates(_: User = Depends(current_user)) -> dict[str, Any]:
    return {"items": AGENT_TEMPLATES, "total": len(AGENT_TEMPLATES)}


@router.get("/credential-refs")
def list_credential_refs(db: Session = Depends(get_db), _: User = Depends(require_admin)) -> dict[str, Any]:
    """Return credential reference names only — never secret values."""
    refs = [{"ref": "AGNOGUARD_AI_API_KEY", "scope": "system", "configured": bool(ai_settings.status().get("configured"))}]
    for s in db.scalars(select(ProductSetting).where(ProductSetting.secret.is_(True))).all():
        refs.append({"ref": f"product:{s.product_id}:{s.name}", "scope": s.scope, "configured": True})
    return {"items": refs, "total": len(refs)}


@router.get("/custom-agents")
def list_custom_agents(db: Session = Depends(get_db), _: User = Depends(current_user)) -> dict[str, Any]:
    rows = db.scalars(select(CustomAgent).order_by(CustomAgent.updated_at.desc())).all()
    return {"items": [_to_out(r) for r in rows], "total": len(rows)}


@router.get("/custom-agents/{agent_id}")
def get_custom_agent(agent_id: str, db: Session = Depends(get_db), _: User = Depends(current_user)) -> dict[str, Any]:
    row = db.get(CustomAgent, agent_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Custom agent '{agent_id}' not found.")
    return _to_out(row)


@router.post("/custom-agents", status_code=status.HTTP_201_CREATED)
def create_custom_agent(
    body: CustomAgentIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
    request: Request = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    agent_id = (body.id or _slugify(body.name)).strip().lower()
    if not _SLUG_RE.match(agent_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Agent ID must be 3-64 lowercase alphanumeric/hyphen characters.")
    if db.get(CustomAgent, agent_id) is not None or AgentRegistry.get_definition(agent_id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Agent '{agent_id}' already exists.")
    if body.development_status == "Planned" and body.enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Planned agents cannot be enabled.")
    _validate_tools(body.assigned_tools)

    row = CustomAgent(
        id=agent_id,
        name=body.name.strip(),
        description=body.description.strip(),
        organization=body.organization,
        role=body.role.strip(),
        category=body.category,
        provider=body.provider,
        model=(body.model or "").strip() or None,
        temperature=body.temperature,
        max_tokens=body.max_tokens,
        credential_ref=body.credential_ref,
        purpose=body.purpose.strip(),
        responsibilities=body.responsibilities,
        tasks=body.tasks,
        expected_outcomes=body.expected_outcomes,
        system_prompt=body.system_prompt,
        assigned_tools=body.assigned_tools,
        execution_scope=body.execution_scope,
        read_access=body.read_access,
        write_access=body.write_access,
        restrictions=body.restrictions,
        requires_approval=body.requires_approval,
        input_schema_spec=body.input_schema_spec,
        output_schema_spec=body.output_schema_spec,
        timeout_s=body.timeout_s,
        max_retries=body.max_retries,
        token_budget=body.token_budget,
        max_concurrent_runs=body.max_concurrent_runs,
        context_config=body.context_config,
        workflow_assignments=body.workflow_assignments,
        development_status=body.development_status,
        enabled=body.enabled,
        published=body.published,
        current_version=1,
        template_id=body.template_id,
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(row)
    db.flush()

    ver = AgentVersion(
        agent_id=row.id,
        version=1,
        snapshot=_snapshot(row),
        change_note=body.change_note or "Initial version",
        created_by=user.id,
    )
    db.add(ver)
    _sync_agent_config(db, row, user.id)
    db.commit()
    db.refresh(row)

    _register_dynamic(row)
    audit.record(db, user.id, "agent.create", "agent", row.id, {"name": row.name, "organization": row.organization, "version": 1}, request)
    return _to_out(row)


@router.put("/custom-agents/{agent_id}")
def update_custom_agent(
    agent_id: str,
    body: CustomAgentIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
    request: Request = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    row = db.get(CustomAgent, agent_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Custom agent '{agent_id}' not found.")
    if body.development_status == "Planned" and body.enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Planned agents cannot be enabled.")
    _validate_tools(body.assigned_tools)

    for field in (
        "name", "description", "organization", "role", "category", "provider", "temperature",
        "max_tokens", "credential_ref", "purpose", "responsibilities", "tasks", "expected_outcomes",
        "system_prompt", "assigned_tools", "execution_scope", "read_access", "write_access",
        "restrictions", "requires_approval", "input_schema_spec", "output_schema_spec",
        "timeout_s", "max_retries", "token_budget", "max_concurrent_runs", "context_config",
        "workflow_assignments", "development_status", "enabled", "published",
    ):
        setattr(row, field, getattr(body, field))
    row.model = (body.model or "").strip() or None
    row.current_version += 1
    row.updated_by = user.id

    ver = AgentVersion(
        agent_id=row.id,
        version=row.current_version,
        snapshot=_snapshot(row),
        change_note=body.change_note or f"Updated to v{row.current_version}",
        created_by=user.id,
    )
    db.add(ver)
    _sync_agent_config(db, row, user.id)
    db.commit()
    db.refresh(row)

    _register_dynamic(row)
    audit.record(db, user.id, "agent.update", "agent", row.id, {"version": row.current_version, "enabled": row.enabled}, request)
    return _to_out(row)


@router.post("/custom-agents/{agent_id}/publish")
def publish_custom_agent(
    agent_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
    request: Request = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    row = db.get(CustomAgent, agent_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Custom agent '{agent_id}' not found.")
    if row.development_status == "Planned":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Planned agents cannot be published.")
    if not row.system_prompt.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "System prompt is required before publishing.")

    row.published = True
    if row.development_status == "In Development":
        row.development_status = "Implemented"
    row.enabled = True
    row.updated_by = user.id
    _sync_agent_config(db, row, user.id)
    db.commit()
    db.refresh(row)

    _register_dynamic(row)
    audit.record(db, user.id, "agent.publish", "agent", row.id, {"version": row.current_version, "status": row.development_status}, request)
    return _to_out(row)


@router.get("/custom-agents/{agent_id}/versions")
def list_custom_agent_versions(agent_id: str, db: Session = Depends(get_db), _: User = Depends(current_user)) -> dict[str, Any]:
    if db.get(CustomAgent, agent_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Custom agent '{agent_id}' not found.")
    rows = db.scalars(select(AgentVersion).where(AgentVersion.agent_id == agent_id).order_by(AgentVersion.version.desc())).all()
    return {
        "items": [
            {
                "id": v.id,
                "agent_id": v.agent_id,
                "version": v.version,
                "change_note": v.change_note,
                "snapshot": v.snapshot,
                "created_by": v.created_by,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in rows
        ],
        "total": len(rows),
    }


@router.post("/custom-agents/{agent_id}/rollback/{version}")
def rollback_custom_agent(
    agent_id: str,
    version: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
    request: Request = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    row = db.get(CustomAgent, agent_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Custom agent '{agent_id}' not found.")
    target = db.scalars(select(AgentVersion).where(AgentVersion.agent_id == agent_id, AgentVersion.version == version)).first()
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Version {version} not found for '{agent_id}'.")

    snap = target.snapshot
    for field in (
        "name", "description", "organization", "role", "category", "provider", "model", "temperature",
        "max_tokens", "credential_ref", "purpose", "responsibilities", "tasks", "expected_outcomes",
        "system_prompt", "assigned_tools", "execution_scope", "read_access", "write_access",
        "restrictions", "requires_approval", "input_schema_spec", "output_schema_spec",
        "timeout_s", "max_retries", "token_budget", "max_concurrent_runs", "context_config",
        "workflow_assignments", "development_status", "enabled", "published",
    ):
        if field in snap:
            setattr(row, field, snap[field])
    row.current_version += 1
    row.updated_by = user.id

    ver = AgentVersion(
        agent_id=row.id,
        version=row.current_version,
        snapshot=_snapshot(row),
        change_note=f"Rolled back to v{version}",
        created_by=user.id,
    )
    db.add(ver)
    _sync_agent_config(db, row, user.id)
    db.commit()
    db.refresh(row)

    _register_dynamic(row)
    audit.record(db, user.id, "agent.rollback", "agent", row.id, {"rolled_back_to": version, "new_version": row.current_version}, request)
    return _to_out(row)


@router.post("/custom-agents/{agent_id}/playground")
def run_custom_agent_playground(
    agent_id: str,
    body: PlaygroundRunIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
    request: Request = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    """Execute a real test run through AgentRuntime and return response, tool calls, and evidence."""
    row = db.get(CustomAgent, agent_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Custom agent '{agent_id}' not found.")
    if row.development_status == "Planned":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Planned agents cannot be executed in the playground.")

    _register_dynamic(row)
    _sync_agent_config(db, row, user.id)
    if not row.enabled:
        cfg = db.scalars(select(AgentConfig).where(AgentConfig.agent_id == row.id, AgentConfig.product_id.is_(None))).first()
        if cfg:
            cfg.enabled = True

    if body.product_id and db.get(Product, body.product_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found.")
    run = AgentRun(
        agent_id=row.id,
        product_id=body.product_id,
        input_payload={"prompt": body.prompt, "context": body.context},
        owner_id=user.id,
        status="queued",
        status_detail="Playground execution",
    )
    db.add(run)
    db.commit()
    run_id = run.id

    AgentRuntime.execute_run(run_id)
    db.expire_all()

    # Restore configured enabled state
    if not row.enabled:
        _sync_agent_config(db, row, user.id)
        db.commit()

    finished = db.get(AgentRun, run_id)
    tool_calls = db.scalars(select(AgentToolCall).where(AgentToolCall.run_id == run_id)).all()
    audit.record(db, user.id, "agent.playground", "agent_run", run_id, {"agent_id": agent_id, "status": finished.status if finished else "unknown"}, request)

    return {
        "run_id": run_id,
        "status": finished.status if finished else "failed",
        "output": finished.output_payload if finished else None,
        "summary": finished.summary if finished else None,
        "error": finished.error_message if finished else None,
        "provider": finished.provider if finished else None,
        "model": finished.model if finished else None,
        "prompt_tokens": finished.prompt_tokens if finished else 0,
        "completion_tokens": finished.completion_tokens if finished else 0,
        "tool_calls": [
            {
                "id": tc.id,
                "tool_name": tc.tool_name,
                "status": tc.status,
                "error": tc.error,
                "duration_ms": tc.duration_ms,
            }
            for tc in tool_calls
        ],
    }


@router.get("/audit-logs")
def list_audit_logs(
    action: str | None = Query(None),
    target_id: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> dict[str, Any]:
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{action}%"))
    if target_id:
        stmt = stmt.where(AuditLog.target_id == target_id)
    rows = db.scalars(stmt.order_by(AuditLog.ts.desc()).limit(limit)).all()
    return {
        "items": [
            {
                "id": r.id,
                "ts": r.ts.isoformat() if r.ts else None,
                "actor": r.actor,
                "action": r.action,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "detail": {k: redact(str(v)) if isinstance(v, str) else v for k, v in (r.detail or {}).items()} if r.detail else None,
            }
            for r in rows
        ],
        "total": len(rows),
    }
