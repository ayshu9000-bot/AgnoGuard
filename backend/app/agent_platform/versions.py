"""Configuration versions for every agent, built-in or custom, in the agent_versions table.

Custom agents already write a version on every save (api/agent_management.py). Built-in agents get
one here: when their saved configuration changes, and the first time an assessment uses them.
A version is never changed after it is written, so an assessment can always show the exact
configuration and prompt it was planned with.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import AgentConfig, AgentVersion, CustomAgent
from .registry import AgentRegistry


def prompt_version(system_prompt: str | None) -> str:
    return hashlib.sha256((system_prompt or "").encode()).hexdigest()[:12]


def _org_for_category(category: str) -> str:
    from ..agents import _org_for_category as org  # noqa: PLC0415

    return org(category)


def builtin_snapshot(db: Session, agent_id: str) -> dict[str, Any] | None:
    """The configuration a built-in agent runs with now: its definition plus the saved global config."""
    d = AgentRegistry.get_definition(agent_id)
    if d is None:
        return None
    cfg = db.scalars(select(AgentConfig).where(AgentConfig.agent_id == agent_id, AgentConfig.product_id.is_(None))).first()
    p: dict[str, Any] = dict(cfg.parameters) if cfg and isinstance(cfg.parameters, dict) else {}
    impl = AgentRegistry.get(agent_id)
    try:
        input_schema = impl.input_schema().model_json_schema() if impl else None
        output_schema = impl.output_schema().model_json_schema() if impl else None
    except Exception:
        input_schema = output_schema = None
    system_prompt = p.get("system_prompt") or d.system_prompt or ""
    return {
        "id": d.id,
        "name": d.name,
        "organization": _org_for_category(d.category),
        "category": d.category,
        "role": p.get("role") or "",
        "summary": d.summary,
        "built": d.built,
        "uses_ai": d.uses_ai,
        "enabled": cfg.enabled if cfg else d.built,
        "provider": (cfg.provider_override if cfg else None) or d.default_provider,
        "model": (cfg.model_override if cfg else None) or d.default_model,
        "temperature": cfg.temperature if cfg else None,
        "max_tokens": cfg.max_tokens if cfg else 2048,
        "timeout_s": cfg.timeout_s if cfg else 120.0,
        "system_prompt": system_prompt,
        "purpose": p.get("purpose") or d.summary,
        "responsibilities": list(p.get("responsibilities") or []),
        "tasks": list(p.get("tasks") or []),
        "expected_outcomes": list(p.get("expected_outcomes") or []),
        "assigned_tools": list(p.get("assigned_tools") or d.supported_tools or []),
        "execution_scope": p.get("execution_scope") or "read_only",
        "read_access": p.get("read_access", True),
        "write_access": p.get("write_access", False),
        "requires_approval": p.get("requires_approval", True),
        "restrictions": list(p.get("restrictions") or ([d.rule] if d.rule else [])),
        "input_schema_spec": p.get("input_schema_spec") or input_schema or {},
        "output_schema_spec": p.get("output_schema_spec") or output_schema or {},
        "max_retries": p.get("max_retries", 1),
        "token_budget": p.get("token_budget", 8192),
        "max_concurrent_runs": p.get("max_concurrent_runs", 2),
    }


def _latest(db: Session, agent_id: str) -> AgentVersion | None:
    return db.scalars(select(AgentVersion).where(AgentVersion.agent_id == agent_id).order_by(AgentVersion.version.desc()).limit(1)).first()


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def record_builtin(db: Session, agent_id: str, user_id: str, note: str) -> AgentVersion | None:
    """Write a new version when the built-in agent's configuration differs from its latest one."""
    snap = builtin_snapshot(db, agent_id)
    if snap is None:
        return None
    for _ in range(2):
        latest = _latest(db, agent_id)
        if latest is not None and _same(latest.snapshot, snap):
            return latest
        ver = AgentVersion(agent_id=agent_id, version=(latest.version + 1) if latest else 1, snapshot=snap, change_note=note[:300], created_by=user_id)
        db.add(ver)
        try:
            db.commit()
            return ver
        except IntegrityError:  # another save wrote this version number first
            db.rollback()
    return _latest(db, agent_id)


def current(db: Session, agent_id: str, user_id: str) -> AgentVersion | None:
    """The version in force now. Custom agents: their current version. Built-in: recorded if new."""
    custom = db.get(CustomAgent, agent_id)
    if custom is not None:
        row = db.scalars(select(AgentVersion).where(AgentVersion.agent_id == agent_id, AgentVersion.version == custom.current_version)).first()
        return row or _latest(db, agent_id)
    return record_builtin(db, agent_id, user_id, "Used by an assessment")


def version_out(v: AgentVersion) -> dict[str, Any]:
    snap = dict(v.snapshot or {})
    return {
        "id": v.id,
        "agentId": v.agent_id,
        "version": v.version,
        "changeNote": v.change_note,
        "promptVersion": prompt_version(snap.get("system_prompt")),
        "snapshot": snap,
        "createdBy": v.created_by,
        "createdAt": v.created_at.isoformat() if v.created_at else None,
    }
