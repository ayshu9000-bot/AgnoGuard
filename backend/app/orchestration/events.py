"""Persisted execution events and SSE streaming for autonomous product assessments."""

from __future__ import annotations

import threading
import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import AgentWorkflowRun, ExecutionEvent
from app.testing.redact import redact

_SENSITIVE_KEYS = ("api_key", "apikey", "secret", "password", "token", "authorization", "credential")
_TERMINAL_RUN_STATUSES = {"completed", "failed", "cancelled"}


def _sanitize_value(val: Any) -> Any:
    if isinstance(val, str):
        return redact(val)[:2000]
    if isinstance(val, dict):
        cleaned: dict[str, Any] = {}
        for k, v in val.items():
            ks = str(k).lower()
            if any(s in ks for s in _SENSITIVE_KEYS):
                cleaned[str(k)] = "[REDACTED]"
            else:
                cleaned[str(k)] = _sanitize_value(v)
        return cleaned
    if isinstance(val, list):
        return [_sanitize_value(item) for item in val[:100]]
    return val


def serialize_event(ev: ExecutionEvent) -> dict[str, Any]:
    ts = ev.created_at
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return {
        "id": ev.id,
        "seq": ev.seq,
        "assessmentId": ev.assessment_id,
        "workflowRunId": ev.workflow_run_id,
        "taskId": ev.task_id,
        "agentId": ev.agent_id,
        "organization": ev.organization,
        "eventType": ev.event_type,
        "status": ev.status,
        "severity": ev.severity,
        "durationMs": ev.duration_ms,
        "correlationId": ev.correlation_id,
        "evidenceRef": ev.evidence_ref,
        "details": ev.details or {},
        "timestamp": ts.isoformat(),
    }


def emit_event(
    db: Session,
    *,
    assessment_id: str,
    event_type: str,
    status: str = "info",
    severity: str = "info",
    workflow_run_id: str | None = None,
    task_id: str | None = None,
    agent_id: str | None = None,
    organization: str | None = None,
    duration_ms: int | None = None,
    correlation_id: str | None = None,
    evidence_ref: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist a structured, sanitized execution event with monotonic per-assessment seq."""
    with _SEQ_LOCK:  # tools run in parallel: two events must not take the same seq
        return _store_event(db, assessment_id=assessment_id, event_type=event_type, status=status, severity=severity, workflow_run_id=workflow_run_id, task_id=task_id, agent_id=agent_id, organization=organization, duration_ms=duration_ms, correlation_id=correlation_id, evidence_ref=evidence_ref, details=details)


_SEQ_LOCK = threading.Lock()


def _store_event(db: Session, *, assessment_id: str, event_type: str, status: str, severity: str, workflow_run_id: str | None, task_id: str | None, agent_id: str | None, organization: str | None, duration_ms: int | None, correlation_id: str | None, evidence_ref: str | None, details: dict[str, Any] | None) -> dict[str, Any]:
    max_seq = db.scalar(
        select(func.coalesce(func.max(ExecutionEvent.seq), 0)).where(ExecutionEvent.assessment_id == assessment_id)
    )
    next_seq = int(max_seq or 0) + 1
    ev = ExecutionEvent(
        seq=next_seq,
        assessment_id=assessment_id,
        workflow_run_id=workflow_run_id,
        task_id=task_id,
        agent_id=agent_id,
        organization=organization,
        event_type=event_type,
        status=status,
        severity=severity,
        duration_ms=duration_ms,
        correlation_id=correlation_id,
        evidence_ref=evidence_ref,
        details=_sanitize_value(details or {}),
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)
    return serialize_event(ev)


def emit_scoped(
    event_type: str,
    *,
    status: str = "info",
    severity: str = "info",
    details: dict[str, Any] | None = None,
    duration_ms: int | None = None,
    agent_id: str | None = None,
    organization: str | None = None,
) -> None:
    """Emit an event for the assessment running in this thread (see observability.context).
    Does nothing outside an assessment. Never raises: recording must not break the work."""
    from app.observability import context as scope_context  # noqa: PLC0415

    sc = scope_context.current()
    if not sc.assessment_id:
        return
    try:
        with SessionLocal() as db:
            emit_event(
                db,
                assessment_id=sc.assessment_id,
                workflow_run_id=sc.workflow_run_id,
                task_id=sc.task_id,
                agent_id=agent_id or sc.agent_id,
                organization=organization or sc.organization,
                event_type=event_type,
                status=status,
                severity=severity,
                duration_ms=duration_ms,
                correlation_id=sc.correlation_id,
                details=details,
            )
    except Exception:
        import logging  # noqa: PLC0415

        logging.getLogger(__name__).warning("Couldn't store a %s event", event_type, exc_info=True)


def record_tool(tool: str, run: Any, **details: Any) -> Any:
    """Run one tool (`run()` returns an AdapterOutcome) with `tool.started` / `tool.executed`
    events around it. Outside an assessment it just runs the tool."""
    emit_scoped("tool.started", status="running", details={"tool": tool, **details})
    t0 = time.monotonic()
    try:
        outcome = run()
    except Exception as exc:
        emit_scoped("tool.executed", status="error", severity="error", duration_ms=int((time.monotonic() - t0) * 1000), details={"tool": tool, **details, "error": str(exc)[:300]})
        raise
    status = str(getattr(outcome, "status", "completed"))
    results = list(getattr(outcome, "results", []) or [])
    summary = {
        "tool": tool,
        **details,
        "toolVersion": getattr(outcome, "tool_version", None),
        "results": len(results),
        "failed": sum(1 for r in results if r.status == "failed"),
        "errors": sum(1 for r in results if r.status in ("error", "blocked")),
        "artifacts": len(getattr(outcome, "artifacts", []) or []),
    }
    if getattr(outcome, "detail", None):
        summary["detail"] = str(outcome.detail)[:300]
    severity = "error" if status == "error" else "warning" if status == "blocked" else "info"
    emit_scoped("tool.executed", status=status, severity=severity, duration_ms=int((time.monotonic() - t0) * 1000), details=summary)
    return outcome


def list_events(db: Session, assessment_id: str, after_seq: int = 0) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(ExecutionEvent)
        .where(ExecutionEvent.assessment_id == assessment_id, ExecutionEvent.seq > after_seq)
        .order_by(ExecutionEvent.seq.asc())
    ).all()
    return [serialize_event(r) for r in rows]


def stream_assessment_events(
    assessment_id: str,
    after_seq: int = 0,
    max_seconds: int = 1800,
) -> Iterator[str]:
    """SSE stream backed by persisted ExecutionEvent rows.

    Supports reconnect via `after_seq` / `Last-Event-ID` without duplicate delivery.
    """
    last_seq = max(0, after_seq)
    deadline = time.monotonic() + max_seconds
    idle_ticks = 0

    while time.monotonic() < deadline:
        with SessionLocal() as db:
            events = list_events(db, assessment_id, after_seq=last_seq)
            run = db.scalars(
                select(AgentWorkflowRun)
                .where(AgentWorkflowRun.assessment_id == assessment_id)
                .order_by(AgentWorkflowRun.created_at.desc())
                .limit(1)
            ).first()
            is_terminal = run is not None and run.status in _TERMINAL_RUN_STATUSES

        if events:
            idle_ticks = 0
            for item in events:
                last_seq = max(last_seq, int(item["seq"]))
                payload = json.dumps(item, default=str)
                yield f"id: {item['seq']}\nevent: execution\ndata: {payload}\n\n"
        else:
            idle_ticks += 1
            if idle_ticks >= 30:  # ~15s heartbeat at 0.5s interval
                idle_ticks = 0
                yield ": heartbeat\n\n"

        if is_terminal and not events:
            yield f"event: end\ndata: {json.dumps({'assessmentId': assessment_id, 'status': run.status})}\n\n"
            break

        time.sleep(0.5)
