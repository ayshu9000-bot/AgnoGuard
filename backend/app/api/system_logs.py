"""Global system-level SSE stream for live backend log monitoring."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import BACKEND_DIR
from ..db import SessionLocal, get_db
from ..models import AuditLog, AgentWorkflowRun, ExecutionEvent, TestRun
from ..security import User, require_admin
from ..testing.redact import redact

router = APIRouter(prefix="/system", tags=["system-logs"])

_POLL_INTERVAL = 0.5  # seconds
_MAX_SECONDS = 3600  # 1 hour max stream


def _fmt_ts(ts: datetime | None) -> str:
    if ts is None:
        return datetime.now(UTC).isoformat()
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return ts.isoformat()


def _new_audit_events(db: Session, after_id: int) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(AuditLog).where(AuditLog.id > after_id).order_by(AuditLog.id.asc()).limit(50)
    ).all()
    return [
        {
            "source": "audit",
            "id": r.id,
            "ts": _fmt_ts(r.ts),
            "severity": "warn" if ("fail" in r.action or "block" in r.action or "error" in r.action) else "info",
            "message": f"{r.actor} → {r.action}" + (f" [{r.target_type}/{r.target_id}]" if r.target_id else ""),
            "detail": r.detail,
        }
        for r in rows
    ]


def _new_execution_events(db: Session, after_id: str | None, after_ts: str | None) -> tuple[list[dict[str, Any]], str | None]:
    """Return new ExecutionEvents since `after_ts`. Returns (events, new_after_ts)."""
    q = select(ExecutionEvent).order_by(ExecutionEvent.created_at.asc(), ExecutionEvent.id.asc()).limit(50)
    if after_id:
        # Use id-based pagination to avoid duplicate rows at the same timestamp
        q = q.where(ExecutionEvent.id > after_id)
    rows = db.scalars(q).all()
    events = [
        {
            "source": "execution",
            "id": r.id,
            "ts": _fmt_ts(r.created_at),
            "severity": r.severity or "info",
            "agentId": r.agent_id,
            "organization": r.organization,
            "eventType": r.event_type,
            "status": r.status,
            "assessmentId": r.assessment_id,
            "taskId": r.task_id,
            "durationMs": r.duration_ms,
            "message": _execution_message(r),
            "detail": r.details or {},
        }
        for r in rows
    ]
    new_after_id = rows[-1].id if rows else after_id
    return events, new_after_id


def _execution_message(r: ExecutionEvent) -> str:
    parts = []
    if r.agent_id:
        parts.append(r.agent_id)
    if r.event_type:
        parts.append(r.event_type)
    if r.status and r.status not in ("info", "running"):
        parts.append(f"[{r.status}]")
    detail = r.details or {}
    if "message" in detail:
        parts.append(str(detail["message"])[:120])
    elif "error" in detail:
        parts.append(str(detail["error"])[:120])
    return " · ".join(parts) if parts else r.event_type


def _new_run_events(db: Session, seen_run_ids: set[str]) -> tuple[list[dict[str, Any]], set[str]]:
    """Emit events for new or status-changed runs."""
    rows = db.scalars(
        select(TestRun).order_by(TestRun.created_at.desc()).limit(20)
    ).all()
    events = []
    for r in rows:
        key = f"{r.id}:{r.status}"
        if key not in seen_run_ids:
            seen_run_ids.add(key)
            events.append({
                "source": "test_run",
                "id": r.id,
                "ts": _fmt_ts(r.created_at),
                "severity": "error" if r.status in ("failed", "error") else "info",
                "message": f"Test run {r.capability or ''} → {r.status}",
                "productId": r.product_id,
                "capability": r.capability,
                "status": r.status,
                "detail": {"tool": r.tool, "statusDetail": r.status_detail},
            })
    return events, seen_run_ids


def _new_workflow_events(db: Session, seen_wf_ids: set[str]) -> tuple[list[dict[str, Any]], set[str]]:
    rows = db.scalars(
        select(AgentWorkflowRun).order_by(AgentWorkflowRun.created_at.desc()).limit(20)
    ).all()
    events = []
    for r in rows:
        key = f"{r.id}:{r.status}"
        if key not in seen_wf_ids:
            seen_wf_ids.add(key)
            events.append({
                "source": "workflow",
                "id": r.id,
                "ts": _fmt_ts(r.created_at),
                "severity": "error" if r.status == "failed" else "info",
                "message": f"Workflow {r.id} [{r.mode}] → {r.status}",
                "status": r.status,
                "workflowType": r.mode,
                "assessmentId": r.assessment_id,
                "detail": {},
            })
    return events, seen_wf_ids


def stream_system_logs(after_audit_id: int = 0) -> Iterator[str]:
    """Yields SSE events from audit log, execution events, test runs and workflow runs."""
    last_audit_id = max(0, after_audit_id)
    last_exec_id: str | None = None
    seen_run_ids: set[str] = set()
    seen_wf_ids: set[str] = set()
    deadline = time.monotonic() + _MAX_SECONDS
    idle_ticks = 0

    while time.monotonic() < deadline:
        batch: list[dict[str, Any]] = []

        with SessionLocal() as db:
            # Audit log
            audits = _new_audit_events(db, last_audit_id)
            if audits:
                last_audit_id = audits[-1]["id"]
                batch.extend(audits)

            # Execution events
            exec_events, last_exec_id = _new_execution_events(db, last_exec_id, None)
            batch.extend(exec_events)

            # Test runs
            run_events, seen_run_ids = _new_run_events(db, seen_run_ids)
            batch.extend(run_events)

            # Workflow runs
            wf_events, seen_wf_ids = _new_workflow_events(db, seen_wf_ids)
            batch.extend(wf_events)

        if batch:
            idle_ticks = 0
            # Sort by timestamp
            batch.sort(key=lambda e: e.get("ts", ""))
            for item in batch:
                payload = json.dumps(item, default=str)
                yield f"event: log\ndata: {payload}\n\n"
        else:
            idle_ticks += 1
            if idle_ticks >= 20:  # ~10s
                idle_ticks = 0
                yield ": heartbeat\n\n"

        time.sleep(_POLL_INTERVAL)


@router.get("/events/stream")
def system_events_stream(
    after: int = Query(default=0, ge=0, description="Audit log ID to start from (for reconnect)"),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    _user: User = Depends(require_admin),
) -> StreamingResponse:
    """SSE stream of all backend system events: audit, execution, test runs, workflows."""
    start_after = int(last_event_id or after or 0)
    return StreamingResponse(
        stream_system_logs(after_audit_id=start_after),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.get("/events/recent")
def system_events_recent(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _user: User = Depends(require_admin),
) -> dict[str, Any]:
    """REST snapshot of the most recent system events (no streaming)."""
    audits = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).all()
    exec_evts = db.scalars(
        select(ExecutionEvent).order_by(ExecutionEvent.created_at.desc()).limit(limit)
    ).all()
    runs = db.scalars(select(TestRun).order_by(TestRun.created_at.desc()).limit(20)).all()
    wf_runs = db.scalars(select(AgentWorkflowRun).order_by(AgentWorkflowRun.created_at.desc()).limit(20)).all()

    items: list[dict[str, Any]] = []
    for r in audits:
        items.append({
            "source": "audit",
            "id": str(r.id),
            "ts": _fmt_ts(r.ts),
            "severity": "warn" if ("fail" in r.action or "error" in r.action) else "info",
            "message": f"{r.actor} → {r.action}" + (f" [{r.target_type}/{r.target_id}]" if r.target_id else ""),
            "detail": r.detail,
        })
    for r in exec_evts:
        items.append({
            "source": "execution",
            "id": r.id,
            "ts": _fmt_ts(r.created_at),
            "severity": r.severity or "info",
            "agentId": r.agent_id,
            "organization": r.organization,
            "eventType": r.event_type,
            "status": r.status,
            "assessmentId": r.assessment_id,
            "message": _execution_message(r),
            "detail": r.details or {},
        })
    for r in runs:
        items.append({
            "source": "test_run",
            "id": r.id,
            "ts": _fmt_ts(r.created_at),
            "severity": "error" if r.status in ("failed", "error") else "info",
            "message": f"Test run {r.capability or ''} → {r.status}",
            "status": r.status,
            "detail": {"tool": r.tool, "statusDetail": r.status_detail},
        })
    for r in wf_runs:
        items.append({
            "source": "workflow",
            "id": r.id,
            "ts": _fmt_ts(r.created_at),
            "severity": "error" if r.status == "failed" else "info",
            "message": f"Workflow {r.id} → {r.status}",
            "status": r.status,
            "detail": {},
        })

    items.sort(key=lambda e: e.get("ts", ""), reverse=True)
    return {"items": items[:limit]}


@router.get("/process-logs")
def get_process_logs(
    target: str = Query("backend", pattern="^(backend|frontend)$"),
    lines: int = Query(120, ge=10, le=500),
    _: User = Depends(require_admin),
) -> dict[str, Any]:
    """Return separate tail logs for backend/backend.log or frontend/frontend.log."""
    path = (BACKEND_DIR / "backend.log") if target == "backend" else (BACKEND_DIR.parent / "frontend" / "frontend.log")
    if not path.is_file():
        return {"target": target, "exists": False, "content": f"No {target}.log file found yet."}
    try:
        raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
        return {"target": target, "exists": True, "content": redact("\n".join(raw_lines), limit=20000)}
    except OSError as exc:
        return {"target": target, "exists": False, "content": f"Unable to read {target}.log: {exc}"}
