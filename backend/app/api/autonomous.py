"""Autonomous Product Assessment & Live Execution REST + SSE API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import AgentWorkflowRun, Assessment, ExecutionEvent, TestResult, TestRun
from ..testing import evidence
from ..orchestration import autonomous
from ..orchestration.events import stream_assessment_events
from ..security import User, current_user, require_admin
from .products import get_owned

router = APIRouter(tags=["autonomous-assessment"])


class AutonomousStartIn(BaseModel):
    task_prompt: str = Field(min_length=3, max_length=2000)
    focus_domains: list[str] | None = Field(default=None, alias="focusDomains")

    model_config = {"populate_by_name": True}


class AutonomousApproveIn(BaseModel):
    approval_id: str = Field(min_length=1, max_length=64)
    decision: str = Field(..., pattern="^(approved|denied)$")


@router.post("/products/{product_id}/assessments/autonomous", status_code=status.HTTP_201_CREATED)
def start_autonomous(
    product_id: str,
    body: AutonomousStartIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    product = get_owned(db, product_id, user)
    try:
        out = autonomous.start_autonomous_assessment(
            db,
            product=product,
            task_prompt=body.task_prompt.strip(),
            owner_email=user.email,
            user_id=user.id,
            focus_domains=body.focus_domains,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    audit.record(
        db,
        user.id,
        "assessment.autonomous.start",
        "assessment",
        out["assessmentId"],
        {"productId": product_id, "domains": out["plan"]["domains"]},
        request,
    )
    return out


@router.get("/assessments/{assessment_id}/autonomous")
def get_autonomous(
    assessment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    get_owned(db, assessment.product_id, user)
    return autonomous.get_autonomous_snapshot(db, assessment_id)


@router.get("/assessments/{assessment_id}/agents")
def list_assessment_agents(
    assessment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    """Every registered agent and what it did in this assessment (selected, ran, finished, ...)."""
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    get_owned(db, assessment.product_id, user)
    return autonomous.assessment_agents(db, assessment_id)


@router.get("/assessments/{assessment_id}/autonomous/events")
def stream_autonomous_events(
    assessment_id: str,
    after_seq: int = Query(default=0, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> StreamingResponse:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    get_owned(db, assessment.product_id, user)

    cursor = after_seq
    if cursor == 0 and last_event_id and last_event_id.isdigit():
        cursor = int(last_event_id)

    return StreamingResponse(
        stream_assessment_events(assessment_id, after_seq=cursor),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/assessments/{assessment_id}/autonomous/approve")
def approve_autonomous(
    assessment_id: str,
    body: AutonomousApproveIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
) -> dict[str, Any]:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    get_owned(db, assessment.product_id, user)
    try:
        out = autonomous.approve_autonomous(db, assessment_id, body.approval_id, body.decision, user.id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    audit.record(db, user.id, "assessment.autonomous.approve", "assessment", assessment_id, body.model_dump(), request)
    return out


@router.post("/assessments/{assessment_id}/autonomous/cancel")
def cancel_autonomous(
    assessment_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    get_owned(db, assessment.product_id, user)
    try:
        out = autonomous.cancel_autonomous(db, assessment_id, user.id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    audit.record(db, user.id, "assessment.autonomous.cancel", "assessment", assessment_id, {}, request)
    return out


# Which planned task's domain a check belongs to, when the task does not name the tool itself.
_CAPABILITY_DOMAIN = {"ui": "qa", "api": "qa", "performance": "qa", "security": "security", "deployment": "devops"}


def _task_matcher(db: Session, assessment_id: str):
    """A function (tool, capability) -> the id of the plan task that ran it, or None.
    A task that lists the tool wins; otherwise the first task of the capability's domain."""
    run = db.scalars(
        select(AgentWorkflowRun).where(AgentWorkflowRun.assessment_id == assessment_id).order_by(AgentWorkflowRun.created_at.desc()).limit(1)
    ).first()
    tasks = ((run.state_summary or {}).get("plan") or {}).get("tasks") or [] if run else []

    def match(tool: str | None, capability: str | None) -> str | None:
        t = (tool or "").lower()
        for task in tasks:
            if t and t in [x.lower() for x in task.get("tools") or []]:
                return task.get("taskId")
        domain = _CAPABILITY_DOMAIN.get((capability or "").lower(), (capability or "").lower())
        return next((task.get("taskId") for task in tasks if task.get("domain") == domain), None)

    return match


@router.get("/assessments/{assessment_id}/tool-logs")
def get_assessment_tool_logs(
    assessment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    """Return separate per-tool logs (Browser Use, Schemathesis, Locust, Security scanners, Pytest) for an assessment."""
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    get_owned(db, assessment.product_id, user)

    runs = db.scalars(
        select(TestRun)
        .where(TestRun.product_id == assessment.product_id)
        .order_by(TestRun.created_at.desc())
        .limit(25)
    ).all()

    task_of = _task_matcher(db, assessment_id)
    items: list[dict[str, Any]] = []
    tests: list[dict[str, Any]] = []
    seen_tools: set[str] = set()
    matched_run_ids: list[str] = []

    # Runs filed under another assessment never belong here. Runs filed under none (a check the
    # assessment did not list) belong only if they started while this assessment's workflow ran.
    wf = db.scalars(
        select(AgentWorkflowRun).where(AgentWorkflowRun.assessment_id == assessment_id).order_by(AgentWorkflowRun.created_at.desc()).limit(1)
    ).first()
    window_start = wf.created_at if wf else assessment.created_at
    window_end = wf.finished_at if wf and wf.finished_at else None

    def _naive(t):
        return t.replace(tzinfo=None) if t is not None and t.tzinfo else t

    for run in runs:
        if run.assessment_id and run.assessment_id != assessment_id:
            continue
        if not run.assessment_id:
            created = _naive(run.created_at)
            if created is None or created < _naive(window_start) or (window_end is not None and created > _naive(window_end)):
                continue
        matched_run_ids.append(run.id)
        tool_key = (run.tool or run.capability or "").lower()
        if tool_key:
            seen_tools.add(tool_key)
        logs: list[dict[str, Any]] = []
        screenshots: list[dict[str, str]] = []
        for art in run.artifacts or []:
            name = str(art.get("name") or "")
            label = str(art.get("label") or name)
            if name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                screenshots.append({"name": name, "label": label, "url": f"/api/v1/runs/{run.id}/artifacts/{name}"})
                continue
            if not name.endswith((".log", ".txt")):
                continue
            text = ""
            try:
                path = evidence.artifact_path(run.id, name)
                if path.is_file():
                    raw = path.read_text(encoding="utf-8", errors="replace")
                    text = raw[-25_000:]
            except Exception:
                text = ""
            logs.append({"name": name, "label": label, "content": text})

        items.append(
            {
                "runId": run.id,
                "taskId": task_of(run.tool, run.capability),
                "capability": run.capability,
                "tool": run.tool or run.capability,
                "status": run.status,
                "statusDetail": run.status_detail,
                "error": run.error,
                "startedAt": run.started_at.isoformat() if run.started_at else None,
                "finishedAt": run.finished_at.isoformat() if run.finished_at else None,
                "logs": logs,
                "screenshots": screenshots,
            }
        )
        if run.status in ("queued", "running"):
            tests.append(
                {
                    "id": run.id,
                    "runId": run.id,
                    "tool": run.tool or run.capability,
                    "capability": run.capability,
                    "name": f"{(run.tool or run.capability).upper()} ({run.capability})",
                    "status": "running",
                    "severity": "info",
                    "description": run.status_detail or "Executing…",
                    "error": None,
                    "durationMs": None,
                    "createdAt": run.started_at.isoformat() if run.started_at else run.created_at.isoformat(),
                }
            )

    if matched_run_ids:
        db_results = db.scalars(
            select(TestResult).where(TestResult.run_id.in_(matched_run_ids)).order_by(TestResult.executed_at.asc())
        ).all()
        for tr in db_results:
            tests.append(
                {
                    "id": tr.id,
                    "runId": tr.run_id,
                    "tool": tr.capability,
                    "capability": tr.capability,
                    "name": tr.name,
                    "status": tr.status,
                    "severity": tr.severity,
                    "description": tr.description,
                    "error": tr.error,
                    "durationMs": tr.duration_ms,
                    "createdAt": tr.executed_at.isoformat() if tr.executed_at else None,
                }
            )

    # Also include tool execution events emitted directly by LangGraph subgraphs (e.g. pytest, semgrep, etc.)
    evt_rows = db.scalars(
        select(ExecutionEvent)
        .where(ExecutionEvent.assessment_id == assessment_id)
        .order_by(ExecutionEvent.seq.asc())
    ).all()
    subgraph_tools: dict[str, dict[str, Any]] = {}
    for ev in evt_rows:
        if not ev.event_type.startswith("tool."):
            continue
        d = ev.details or {}
        t_name = str(d.get("tool") or d.get("scanner") or d.get("capability") or "tool").strip()
        if t_name.lower() in seen_tools:
            continue
        entry = subgraph_tools.setdefault(
            t_name,
            {
                "runId": f"evt_{t_name.lower()}",
                "taskId": ev.task_id or task_of(t_name, ev.organization),
                "capability": ev.organization or "qa",
                "tool": t_name,
                "status": ev.status,
                "statusDetail": None,
                "error": None,
                "startedAt": ev.created_at.isoformat() if ev.created_at else None,
                "finishedAt": None,
                "logs": [],
                "screenshots": [],
                "_lines": [],
            },
        )
        entry["status"] = ev.status
        if ev.status in ("completed", "passed", "failed", "error", "blocked", "skipped") and ev.created_at:
            entry["finishedAt"] = ev.created_at.isoformat()
        err_msg = d.get("error") or d.get("message")
        if err_msg and ev.status in ("failed", "error", "blocked"):
            entry["error"] = str(err_msg)
        ts = ev.created_at.strftime("%H:%M:%S") if ev.created_at else ""
        line = f"[{ts}] {ev.event_type} ({ev.status})"
        if d.get("summary"):
            line += f" — {d['summary']}"
        if err_msg:
            line += f" — ERROR: {err_msg}"
        entry["_lines"].append(line)

    for t_name, entry in subgraph_tools.items():
        lines = entry.pop("_lines")
        entry["logs"] = [{"name": f"{t_name}.log", "label": f"{t_name} output", "content": "\n".join(lines)}]
        items.append(entry)
        mapped_status = (
            "passed"
            if entry["status"] in ("completed", "passed", "ok")
            else "failed"
            if entry["status"] in ("failed", "error")
            else "blocked"
            if entry["status"] in ("blocked", "skipped")
            else "running"
        )
        tests.append(
            {
                "id": entry["runId"],
                "runId": entry["runId"],
                "tool": t_name,
                "capability": entry["capability"],
                "name": f"{t_name} ({entry['capability']})",
                "status": mapped_status,
                "severity": "high" if mapped_status == "failed" else "info",
                "description": entry["error"] or f"Executed {t_name}",
                "error": entry["error"],
                "durationMs": None,
                "createdAt": entry["startedAt"],
            }
        )

    summary = {
        "passed": sum(1 for t in tests if t["status"] in ("passed", "completed")),
        "running": sum(1 for t in tests if t["status"] in ("running", "queued")),
        "failed": sum(1 for t in tests if t["status"] in ("failed", "error")),
        "blocked": sum(1 for t in tests if t["status"] in ("blocked", "skipped")),
        "total": len(tests),
    }
    return {"items": items, "tests": tests, "summary": summary}
