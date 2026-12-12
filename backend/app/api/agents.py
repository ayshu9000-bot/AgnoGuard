"""Agent Platform REST API Routers."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..agent_platform.adapters import job_queue_adapter  # registers job handler
from ..agent_platform.agents.ai_security import AISecurityAgent
from ..agent_platform.agents.devops_lead import DevOpsLeadAgent
from ..agent_platform.agents.orchestrator_agent import OrchestratorAgent
from ..agent_platform.agents.qa_lead import QALeadAgent
from ..agent_platform.agents.reachability import ReachabilityAgent
from ..agent_platform.agents.red_team import RedTeamAgent
from ..agent_platform.agents.security_lead import SecurityLeadAgent
from ..agent_platform.agents.testing_agent import TestingAgent
from ..agent_platform.agents.threat_modelling import ThreatModellingAgent
from .. import ai_settings
from ..agent_platform import versions as agent_versions
from ..agent_platform.config import effective
from ..agent_platform.registry import AgentRegistry
from ..agent_platform.runtime import transition
from ..agent_platform.tools.registry import ToolRegistry
from .. import agents as legacy_agents, audit, product_settings
from ..config import settings
from ..db import get_db
from ..jobs import enqueue
from ..models import AgentConfig, AgentEvalMetric, AgentRun, AgentToolCall, AgentVersion, AgentWorkflowRun, Assessment, CustomAgent, Job, Product, TestPlan, TestRun, utcnow
from ..testing.redact import redact
from ..security import User, current_user, require_admin

# Register initial built concrete agents in registry
AgentRegistry.register(TestingAgent())
AgentRegistry.register(OrchestratorAgent())
AgentRegistry.register(QALeadAgent())
AgentRegistry.register(SecurityLeadAgent())
AgentRegistry.register(DevOpsLeadAgent())
for _agent in (ThreatModellingAgent(), AISecurityAgent(), ReachabilityAgent(), RedTeamAgent()):
    AgentRegistry.register(_agent)

router = APIRouter(tags=["agents"])


# ─── Pydantic Schemas ─────────────────────────────────────────────────────

class AgentConfigUpdate(BaseModel):
    """What can be saved. Every field here is applied when the agent runs (agent_platform/config.py).
    `parameters` is stored but no agent reads it yet."""

    enabled: bool = True
    provider_override: str | None = Field(None, max_length=60)

    @field_validator("provider_override")
    @classmethod
    def _known_provider(cls, value: str | None) -> str | None:
        name = (value or "").strip().lower()
        if name and not name.startswith("gemini") and name not in {p["id"] for p in ai_settings.PROVIDERS}:
            raise ValueError("Unknown AI provider.")
        return value
    model_override: str | None = Field(None, max_length=150)
    temperature: float | None = Field(None, ge=0.0, le=2.0)
    max_tokens: int = Field(2048, ge=256, le=8192)
    timeout_s: float = Field(120.0, ge=10.0, le=900.0)
    parameters: dict[str, Any] = Field(default_factory=dict)

class AgentRunTrigger(BaseModel):
    product_id: str | None = None
    assessment_id: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


# ─── Agent Endpoints ──────────────────────────────────────────────────────

def _known_agent(agent_id: str) -> None:
    if AgentRegistry.get_definition(agent_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Agent '{agent_id}' not found.")


def _known_product(db: Session, product_id: str | None) -> None:
    if product_id is not None and db.get(Product, product_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found.")


def _config_out(agent_id: str, product_id: str | None, cfg: AgentConfig | None) -> dict[str, Any]:
    """The saved configuration, or the defaults with `saved: false`. Never any secret."""
    reg_def = AgentRegistry.get_definition(agent_id)
    default_prompt = (reg_def.system_prompt if reg_def else "") or ""
    saved_params = dict(cfg.parameters) if cfg and isinstance(cfg.parameters, dict) else {}
    effective_prompt = saved_params.get("system_prompt") or default_prompt

    return {
        "agent_id": agent_id,
        "product_id": product_id,
        "saved": cfg is not None,
        "enabled": cfg.enabled if cfg else True,
        "provider_override": cfg.provider_override if cfg else None,
        "model_override": cfg.model_override if cfg else None,
        "temperature": cfg.temperature if cfg else None,
        "max_tokens": cfg.max_tokens if cfg else 2048,
        "timeout_s": cfg.timeout_s if cfg else 120.0,
        "system_prompt": effective_prompt,
        "default_system_prompt": default_prompt,
        "parameters": {**saved_params, "system_prompt": effective_prompt},
        "updated_at": _iso(cfg.updated_at) if cfg and cfg.updated_at else None,
    }


def _find_config(db: Session, agent_id: str, product_id: str | None) -> AgentConfig | None:
    return db.scalars(select(AgentConfig).where(AgentConfig.agent_id == agent_id, AgentConfig.product_id == product_id)).first()


@router.get("/agents/{agent_id}/config")
def get_agent_config(
    agent_id: str,
    product_id: str | None = Query(None),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> dict[str, Any]:
    _known_agent(agent_id)
    _known_product(db, product_id)
    return _config_out(agent_id, product_id, _find_config(db, agent_id, product_id))


@router.put("/agents/{agent_id}/config")
def set_agent_config(
    agent_id: str,
    input_cfg: AgentConfigUpdate,
    product_id: str | None = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
    request: Request = None,  # type: ignore[assignment]  # FastAPI supplies it; direct calls may omit it
) -> dict[str, Any]:
    _known_agent(agent_id)
    _known_product(db, product_id)
    agent_def = AgentRegistry.get_definition(agent_id)
    if agent_def and not agent_def.built and input_cfg.enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Planned agent '{agent_id}' cannot be enabled or executed.")

    if not input_cfg.enabled and agent_id in legacy_agents.CRITICAL_AGENTS:
        wf_stmt = select(func.count()).select_from(AgentWorkflowRun).where(AgentWorkflowRun.status.in_(("queued", "running", "awaiting_approval")))
        tr_stmt = select(func.count()).select_from(TestRun).where(TestRun.status.in_(("queued", "running")))
        tp_stmt = select(func.count()).select_from(TestPlan).where(TestPlan.status.in_(("drafting", "running")))
        if product_id is not None:
            wf_stmt = wf_stmt.where(AgentWorkflowRun.product_id == product_id)
            tr_stmt = tr_stmt.where(TestRun.product_id == product_id)
            tp_stmt = tp_stmt.where(TestPlan.product_id == product_id)
        active_deps = (db.scalar(wf_stmt) or 0) + (db.scalar(tr_stmt) or 0) + (db.scalar(tp_stmt) or 0)
        if active_deps > 0:
            audit.record(
                db, user.id, "agent.config.blocked", "agent", agent_id,
                {"product": product_id, "reason": "active_workflows_depend_on_critical_agent", "active_dependencies": active_deps}, request,
            )
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Cannot disable critical agent '{agent_id}' while {active_deps} active workflow(s) or run(s) depend on it.",
            )

    prev_cfg = _find_config(db, agent_id, product_id)
    previous_enabled = prev_cfg.enabled if prev_cfg else True

    for attempt in (1, 2):
        cfg = _find_config(db, agent_id, product_id)
        if not cfg:
            cfg = AgentConfig(agent_id=agent_id, product_id=product_id, updated_by=user.id)
            db.add(cfg)
        cfg.enabled = input_cfg.enabled
        cfg.provider_override = input_cfg.provider_override
        cfg.model_override = (input_cfg.model_override or "").strip() or None
        cfg.temperature = input_cfg.temperature
        cfg.max_tokens = input_cfg.max_tokens
        cfg.timeout_s = input_cfg.timeout_s
        cfg.parameters = input_cfg.parameters
        cfg.updated_by = user.id
        try:
            db.commit()
            break
        except IntegrityError:  # another save made the row at the same moment: this one updates it
            db.rollback()
            if attempt == 2:
                raise
    db.refresh(cfg)
    if product_id is None and db.get(CustomAgent, agent_id) is None:  # custom agents version themselves
        agent_versions.record_builtin(db, agent_id, user.id, "Configuration saved")
    audit.record(
        db, user.id, "agent.config", "agent", agent_id,
        {
            "product": product_id,
            "previous_enabled": previous_enabled,
            "enabled": cfg.enabled,
            "provider": cfg.provider_override,
            "model": cfg.model_override,
        },
        request,
    )
    return {"status": "ok", **_config_out(agent_id, product_id, cfg)}

def _utc(dt):
    from datetime import UTC  # noqa: PLC0415

    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def _iso(dt) -> str | None:
    dt = _utc(dt)
    return dt.isoformat() if dt else None


def _duration_ms(run: AgentRun) -> int | None:
    """How long it ran: from start to end. None while it is still going or never started."""
    start, end = _utc(run.started_at), _utc(run.finished_at)
    return int((end - start).total_seconds() * 1000) if start and end else None


def _scrub(value: Any, known: tuple[str, ...] = ()) -> Any:
    """Secrets out of anything sent to the browser, however deep: common key patterns, and the
    product's own saved secrets (`known`). Stored output is scrubbed too, so this is a second net."""
    if isinstance(value, str):
        text = redact(value, limit=200_000) or ""
        return product_settings.redact_known(text, list(known)) if known else text
    if isinstance(value, dict):
        return {k: _scrub(v, known) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v, known) for v in value]
    return value


def _known(db: Session, product_id: str | None) -> tuple[str, ...]:
    return tuple(product_settings.secret_values(db, product_id)) if product_id else ()


def _agent_name(agent_id: str) -> str:
    d = AgentRegistry.get_definition(agent_id)
    return d.name if d else agent_id


def _run_row(r: AgentRun, product_name: str | None = None, known: tuple[str, ...] = ()) -> dict[str, Any]:
    """One run as listed. Same shape everywhere."""
    return {
        "id": r.id,
        "agent_id": r.agent_id,
        "agent_name": _agent_name(r.agent_id),
        "product_id": r.product_id,
        "product_name": product_name,
        "status": r.status,
        "status_detail": r.status_detail,
        "summary": _scrub(r.summary, known),
        "error_code": r.error_code,
        "error": _scrub(r.error_message, known),
        "created_at": _iso(r.created_at),
        "started_at": _iso(r.started_at),
        "finished_at": _iso(r.finished_at),
        "duration_ms": _duration_ms(r),
    }


def _existing_by_key(db: Session, user: User, agent_id: str, key: str) -> AgentRun | None:
    return db.scalars(select(AgentRun).where(AgentRun.owner_id == user.id, AgentRun.agent_id == agent_id, AgentRun.idempotency_key == key)).first()


@router.get("/agents/{agent_id}")
def get_agent(agent_id: str, _: User = Depends(current_user)) -> dict[str, Any]:
    """One agent: what it is, whether it can run, and the input it takes (a JSON schema)."""
    d = AgentRegistry.get_definition(agent_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Agent '{agent_id}' not found.")
    impl = AgentRegistry.get(agent_id)
    return {
        "id": d.id,
        "name": d.name,
        "category": d.category,
        "summary": d.summary,
        "rule": d.rule,
        "built": d.built,
        "runnable": d.built and impl is not None,
        "uses_ai": d.uses_ai,
        "inspired_by": d.inspired_by,
        "supported_tools": list(d.supported_tools),
        "input_schema": impl.input_schema().model_json_schema() if impl else None,
    }


def _known_any(db: Session, agent_id: str) -> None:
    if AgentRegistry.get_definition(agent_id) is None and db.get(CustomAgent, agent_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Agent '{agent_id}' not found.")


@router.get("/agents/{agent_id}/versions")
def list_agent_versions(agent_id: str, db: Session = Depends(get_db), _: User = Depends(current_user)) -> dict[str, Any]:
    """Configuration and prompt versions of any agent, newest first."""
    _known_any(db, agent_id)
    rows = db.scalars(select(AgentVersion).where(AgentVersion.agent_id == agent_id).order_by(AgentVersion.version.desc())).all()
    return {"items": [agent_versions.version_out(v) for v in rows], "total": len(rows)}


@router.get("/agents/{agent_id}/versions/{version}")
def get_agent_version(agent_id: str, version: int, db: Session = Depends(get_db), _: User = Depends(current_user)) -> dict[str, Any]:
    _known_any(db, agent_id)
    row = db.scalars(select(AgentVersion).where(AgentVersion.agent_id == agent_id, AgentVersion.version == version)).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Version {version} not found for '{agent_id}'.")
    return agent_versions.version_out(row)


@router.post("/agents/{agent_id}/runs", status_code=status.HTTP_202_ACCEPTED)
def trigger_agent_run(
    agent_id: str,
    req: AgentRunTrigger,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
    request: Request = None,  # type: ignore[assignment]  # FastAPI supplies it; direct calls may omit it
) -> dict[str, Any]:
    """Start a run. Viewers are refused by `current_user` (it is a write). Same key, same person,
    same agent: the same run, never a second one."""
    key = idempotency_key if isinstance(idempotency_key, str) and idempotency_key.strip() else None
    if key and len(key) > 128:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Idempotency-Key is too long (128 at most).")

    agent_def = AgentRegistry.get_definition(agent_id)
    if not agent_def:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Agent '{agent_id}' not found.")
    if not agent_def.built:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Agent '{agent_id}' is planned and cannot run.")
    agent = AgentRegistry.get(agent_id)
    if agent is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Agent '{agent_id}' has no implementation yet and cannot run.")

    if key and (existing := _existing_by_key(db, user, agent_id, key)):
        return {"run_id": existing.id, "status": existing.status, "idempotent": True}

    if req.product_id and db.get(Product, req.product_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found.")
    if req.assessment_id:
        assessment = db.get(Assessment, req.assessment_id)
        if assessment is None or assessment.product_id != req.product_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found for this product.")
    if not effective(db, agent_id, req.product_id).enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Agent '{agent_id}' is disabled in its configuration.")

    try:  # the agent's own input rules
        params = agent.input_schema().model_validate(req.params).model_dump()
    except ValidationError as exc:
        problems = [{"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors()]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=problems) from exc

    active = db.scalar(select(func.count()).select_from(AgentRun).where(AgentRun.status.in_(("queued", "running")))) or 0
    if active >= settings.agent_max_active_runs:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"{active} agent runs are already waiting or running (the limit is {settings.agent_max_active_runs}). Try again when one finishes.")

    run = AgentRun(agent_id=agent_id, product_id=req.product_id, assessment_id=req.assessment_id, input_payload=params, owner_id=user.id, idempotency_key=key, status_detail="Queued")
    db.add(run)
    try:
        db.commit()
    except IntegrityError:  # two requests with the same key at once: one wins, the other gets that run
        db.rollback()
        existing = _existing_by_key(db, user, agent_id, key) if key else None
        if existing is None:
            raise
        return {"run_id": existing.id, "status": existing.status, "idempotent": True}

    job = enqueue(db=db, job_type="agent.run", owner_id=user.id, product_id=req.product_id, payload={"run_id": run.id, "agent_id": agent_id})
    run.job_id = job.id
    db.commit()
    audit.record(db, user.id, "agent.run.start", "agent_run", run.id, {"agent": agent_id, "product": req.product_id}, request)
    return {"run_id": run.id, "status": "queued"}


def _list_runs(db: Session, *, agent_id: str | None, product_id: str | None, status_filter: str | None, limit: int, offset: int) -> dict[str, Any]:
    query = select(AgentRun, Product.name).outerjoin(Product, Product.id == AgentRun.product_id)
    if agent_id:
        query = query.where(AgentRun.agent_id == agent_id)
    if product_id:
        query = query.where(AgentRun.product_id == product_id)
    if status_filter:
        query = query.where(AgentRun.status == status_filter)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(query.order_by(AgentRun.created_at.desc()).limit(limit).offset(offset)).all()
    secrets: dict[str | None, tuple[str, ...]] = {}
    items = [_run_row(r, name, secrets.setdefault(r.product_id, _known(db, r.product_id))) for r, name in rows]
    return {"items": items, "total": total}


@router.get("/agents/{agent_id}/runs")
def list_agent_runs(
    agent_id: str,
    product_id: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
) -> dict[str, Any]:
    return _list_runs(db, agent_id=agent_id, product_id=product_id, status_filter=None, limit=limit, offset=0)


# ─── Agent Run Detail & Cancellation Endpoints ────────────────────────────

runs_router = APIRouter(tags=["agent-runs"])

RUN_STATUSES = ("queued", "running", "completed", "failed", "cancelled", "timed_out")


@runs_router.get("/agent-runs")
def list_all_runs(
    agent_id: str | None = Query(None),
    product_id: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
) -> dict[str, Any]:
    """Run history across agents, newest first."""
    if status_filter is not None and status_filter not in RUN_STATUSES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"status must be one of: {', '.join(RUN_STATUSES)}.")
    return _list_runs(db, agent_id=agent_id, product_id=product_id, status_filter=status_filter, limit=limit, offset=offset)


@runs_router.get("/agent-runs/{run_id}")
def get_agent_run(
    run_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
) -> dict[str, Any]:
    run = db.get(AgentRun, run_id)
    if not run:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent run not found.")
    product = db.get(Product, run.product_id) if run.product_id else None
    eval_metric = db.scalars(select(AgentEvalMetric).where(AgentEvalMetric.run_id == run_id)).first()
    known = _known(db, run.product_id)

    return {
        **_run_row(run, product.name if product else None, known),
        "can_cancel": run.status in ("queued", "running"),
        "assessment_id": run.assessment_id,
        # What the agent was given and what it produced. Advisory: an agent never sets a verdict.
        "input": _scrub(run.input_payload, known),
        "output": _scrub(run.output_payload, known),
        "provider": run.provider,
        "model": run.model,
        "prompt_tokens": run.prompt_tokens,
        "completion_tokens": run.completion_tokens,
        "total_cost_usd": run.total_cost_usd,
        "evaluation": {"task_completed": eval_metric.task_completed, "latency_ms": eval_metric.latency_ms} if eval_metric else None,
    }


@runs_router.post("/agent-runs/{run_id}/cancel")
def cancel_agent_run(
    run_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
    request: Request = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    run = db.get(AgentRun, run_id)
    if not run:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent run not found.")

    # One conditional update: if the run finished a moment ago, this changes nothing and says so.
    if not transition(run_id, ("queued", "running"), "cancelled", status_detail="Cancelled"):
        db.expire_all()
        return {"status": db.get(AgentRun, run_id).status, "message": "Run already terminated."}

    job = db.get(Job, run.job_id) if run.job_id else None
    if job and job.status in ("queued", "running"):
        job.cancel_requested = True
        if job.status == "queued":
            job.status, job.finished_at = "cancelled", utcnow()
        db.commit()
    audit.record(db, user.id, "agent.run.cancel", "agent_run", run_id, {"agent": run.agent_id}, request)
    return {"status": "cancelled", "run_id": run_id}


@runs_router.get("/agent-runs/{run_id}/tools")
def list_run_tool_calls(
    run_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
) -> dict[str, Any]:
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent run not found.")
    known = _known(db, run.product_id)
    calls = db.scalars(select(AgentToolCall).where(AgentToolCall.run_id == run_id).order_by(AgentToolCall.executed_at)).all()
    items = [
        {
            "id": c.id,
            "tool_name": c.tool_name,
            "arguments": _scrub(c.arguments, known),
            "output": _scrub(c.output, known),
            "status": c.status,
            "error": _scrub(c.error, known),
            "duration_ms": c.duration_ms,
            "executed_at": _iso(c.executed_at),
        }
        for c in calls
    ]
    return {"items": items, "total": len(items)}

# ─── Tools Catalog Endpoint ───────────────────────────────────────────────

tools_router = APIRouter(tags=["tools"])


@tools_router.get("/tools")
def list_tools(_: User = Depends(current_user)) -> dict[str, Any]:
    defs = ToolRegistry.list_definitions()
    items = []
    for d in defs:
        items.append({
            "name": d.name,
            "description": d.description,
            "destructive": d.destructive,
            "needs_approval": d.needs_approval,
            "timeout_s": d.timeout_s,
        })
    return {"items": items, "total": len(items)}


# ─── Chat: a quick check that an agent really reaches its AI model ─────────

_chat_log = __import__("logging").getLogger(__name__)


class AgentChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=4000)


class AgentChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    history: list[AgentChatTurn] = Field(default_factory=list, max_length=10)
    product_id: str | None = None


def _chat_target(db: Session, agent_id: str, product_id: str | None) -> tuple[str, str, str, float | None, int, float]:
    """(provider, model, system prompt, temperature, max tokens, timeout) the agent would really use.
    Raises 404 for an unknown agent, 409 when it has no AI model to talk to."""
    from .. import ai_settings  # noqa: PLC0415

    custom = db.get(CustomAgent, agent_id)
    legacy = next((a for a in legacy_agents.AGENTS if a.id == agent_id), None)
    if legacy is None and custom is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Agent '{agent_id}' not found.")

    if custom is not None and legacy is None:
        if custom.development_status == "Planned" or not custom.enabled:
            raise HTTPException(status.HTTP_409_CONFLICT, "This agent is planned or turned off.")
        provider = (custom.provider or ai_settings.get_provider()).lower()
        model = custom.model or (ai_settings.DEFAULT_MODELS.get(provider) if provider != ai_settings.get_provider() else ai_settings.get_model())
        return provider, model, custom.system_prompt or f"You are {custom.name}.", None, 1024, 60.0

    assert legacy is not None
    if not legacy.built:
        raise HTTPException(status.HTTP_409_CONFLICT, "This agent is planned: nothing runs it yet.")
    if not legacy.uses_ai:
        raise HTTPException(status.HTTP_409_CONFLICT, "This agent runs on fixed rules and has no AI model to chat with.")
    cfg = effective(db, agent_id, product_id)
    if not cfg.enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "This agent is turned off in its configuration.")
    reg_def = AgentRegistry.get_definition(agent_id)
    from ..agent_platform.config import resolve_model  # noqa: PLC0415

    provider = (cfg.provider or ai_settings.get_provider()).lower()
    model = resolve_model(cfg, reg_def.default_model if reg_def else None)
    saved = _find_config(db, agent_id, product_id) or _find_config(db, agent_id, None)
    saved_prompt = saved.parameters.get("system_prompt") if saved and isinstance(saved.parameters, dict) else None
    prompt = saved_prompt or (reg_def.system_prompt if reg_def else "") or f"You are the {legacy.name} in AgnoGuard. {legacy.summary} Rule: {legacy.rule}"
    # A connection check, not a full run: keep the answer short and the wait bounded.
    return provider, model, prompt, cfg.temperature, min(cfg.max_tokens, 1024), min(cfg.timeout_s, 90.0)


@router.post("/agents/{agent_id}/chat")
def chat_with_agent(agent_id: str, body: AgentChatRequest, db: Session = Depends(get_db), _: User = Depends(current_user)) -> dict:
    """Send one message to the agent's own model, with its own system prompt, and return the reply.
    Proves the agent is connected to its LLM. Never saves anything and never runs tools.
    A provider failure is an answer (`ok: false` with the reason), not an HTTP error."""
    import time  # noqa: PLC0415

    from .. import ai_settings  # noqa: PLC0415
    from ..agent_platform.models.base import ChatMessage  # noqa: PLC0415
    from ..agent_platform.models.exceptions import ModelProviderError  # noqa: PLC0415
    from ..agent_platform.models.factory import ModelProviderFactory  # noqa: PLC0415

    _known_product(db, body.product_id)
    provider, model, prompt, temperature, max_tokens, timeout_s = _chat_target(db, agent_id, body.product_id)
    base = {"agent_id": agent_id, "provider": provider, "model": model}
    if not ai_settings.get_api_key():
        return {**base, "ok": False, "reply": None, "error": "No AI key is set. Add AGNOGUARD_AI_API_KEY to backend/.env and restart the backend.", "latency_ms": 0}

    messages = [ChatMessage(role="system", content=prompt)]
    messages += [ChatMessage(role=t.role, content=t.content) for t in body.history]
    messages.append(ChatMessage(role="user", content=body.message))
    started = time.monotonic()
    try:
        res = ModelProviderFactory.get_provider(provider).generate(
            model=model, messages=messages, temperature=0.2 if temperature is None else temperature, max_tokens=max_tokens, timeout_s=timeout_s
        )
    except ModelProviderError as exc:
        return {**base, "ok": False, "reply": None, "error": f"{type(exc).__name__}: {redact(str(exc))}", "latency_ms": int((time.monotonic() - started) * 1000)}
    except Exception:  # noqa: BLE001 - shown to the user as a failed check
        _chat_log.exception("Agent chat failed for %s", agent_id)
        return {**base, "ok": False, "reply": None, "error": "The model call failed unexpectedly. See the backend log.", "latency_ms": int((time.monotonic() - started) * 1000)}
    return {
        **base,
        "ok": True,
        "reply": res.content,
        "model": res.model or model,
        "error": None,
        "latency_ms": int((time.monotonic() - started) * 1000),
        "prompt_tokens": res.prompt_tokens,
        "completion_tokens": res.completion_tokens,
    }
