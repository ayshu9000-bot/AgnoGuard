"""Workflow orchestration service — start, advance, cancel and resume.

Phase 3: driven by JobRunner with pause/resume. Completion hooks enqueue `workflow.resume` jobs;
the handler calls `advance` with the new state fragment. Idempotent: the handler checks the
awaiting field before acting.
"""

import logging
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import jobs
from app.config import settings as app_settings
from app.db import SessionLocal
from app.models import AgentWorkflowRun, Assessment, Product, utcnow

from .checkpoints import get_checkpointer
from .graph import build_graph
from .state import WorkflowState

log = logging.getLogger(__name__)

ACTIVE = ("queued", "running", "paused")
FINAL = ("completed", "failed", "cancelled")


def start(db: Session, assessment_id: str, user_id: str) -> AgentWorkflowRun:
    """Create a workflow run for an assessment that opted in (shadow or langgraph engine).
    One active run per assessment: a second start returns the existing one."""
    assessment = db.get(Assessment, assessment_id)
    product = db.get(Product, assessment.product_id) if assessment else None
    if assessment is None or product is None:
        raise LookupError("Assessment or product not found.")
    existing = db.scalars(
        select(AgentWorkflowRun).where(AgentWorkflowRun.assessment_id == assessment.id, AgentWorkflowRun.status.in_(ACTIVE))
    ).first()
    if existing is not None:
        return existing
    mode = assessment.workflow_engine if assessment.workflow_engine in ("shadow", "langgraph") else "shadow"
    run = AgentWorkflowRun(assessment_id=assessment.id, product_id=product.id, mode=mode, owner_id=user_id, status="queued")
    db.add(run)
    db.commit()
    return run


def initial_state(run: AgentWorkflowRun) -> WorkflowState:
    return WorkflowState(
        workflow_run_id=run.id,
        assessment_id=run.assessment_id,
        product_id=run.product_id,
        owner_id=run.owner_id,
        mode=run.mode,  # type: ignore[arg-type]
    )


def _summary(result: dict[str, Any]) -> dict[str, Any]:
    def plain(v: Any) -> Any:
        return v.model_dump() if hasattr(v, "model_dump") else v

    return {
        "phase": result.get("phase"),
        "preview_verdict": result.get("preview_verdict"),
        "preview_reasons": result.get("preview_reasons"),
        "check_states": {k: plain(v) for k, v in (result.get("check_states") or {}).items()},
        "intents": result.get("intents") or [],
        "iterations": result.get("iterations"),
    }


def evaluate(run_id: str) -> dict[str, Any]:
    """Run the graph once for a workflow run and record the outcome. Phase 2: the whole shadow
    lifecycle in one pass — nothing is executed, only evaluated and recorded."""
    graph = build_graph(get_checkpointer())
    with SessionLocal() as db:
        run = db.get(AgentWorkflowRun, run_id)
        if run is None or run.status in FINAL:
            return {"status": "skipped"}
        assessment = db.get(Assessment, run.assessment_id)
        product = db.get(Product, run.product_id)
        state = initial_state(run)
        run.status = "running"
        db.commit()

    if assessment is None or product is None:
        with SessionLocal() as db:
            run = db.get(AgentWorkflowRun, run_id)
            if run is not None and run.status not in FINAL:
                run.status, run.finished_at = "failed", utcnow()
                db.commit()
        return {"status": "failed", "error": "Assessment or product not found."}

    try:
        result = graph.invoke(state.model_dump(), config={"configurable": {"thread_id": run_id}})
    except Exception as exc:
        log.exception("Workflow run %s failed", run_id)
        with SessionLocal() as db:
            run = db.get(AgentWorkflowRun, run_id)
            if run is not None and run.status not in FINAL:
                run.status, run.finished_at = "failed", utcnow()
                run.state_summary = {"phase": "failed", "error": str(exc)[:500]}
                db.commit()
        return {"status": "failed", "error": str(exc)[:500]}

    phase = result.get("phase")
    with SessionLocal() as db:
        run = db.get(AgentWorkflowRun, run_id)
        if run is not None and run.status not in FINAL:
            run.status = "completed" if phase == "done" else ("failed" if phase == "failed" else "paused")
            run.state_summary = _summary(result)
            run.iterations = result.get("iterations") or 0
            if run.status in FINAL:
                run.finished_at = utcnow()
            db.commit()
    return {"status": run.status if run else "unknown", "phase": phase}


def advance(db: Session, run_id: str, fragment: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run one graph step for a workflow run, optionally with a state fragment (from a resume job).
    Idempotent: the handler claims the run via conditional UPDATE on awaiting. Shadow mode skips
    execution (intents are recorded only)."""
    run = db.get(AgentWorkflowRun, run_id)
    if run is None or run.status in FINAL:
        return {"status": "skipped"}
    if run.awaiting is not None and fragment is None:
        # No resume data but still awaiting? Skip.
        return {"status": "waiting"}

    # Claim: if awaiting matches the fragment's kind/ref, clear it. Idempotent resume.
    if fragment:
        kind, ref = fragment.get("kind"), fragment.get("ref")
        if run.awaiting != kind or run.awaiting_ref != ref:
            return {"status": "stale"}
        updated = db.execute(
            update(AgentWorkflowRun).where(AgentWorkflowRun.id == run_id, AgentWorkflowRun.awaiting == kind, AgentWorkflowRun.awaiting_ref == ref).values(awaiting=None, awaiting_ref=None)
        )
        db.commit()
        if updated.rowcount == 0:
            return {"status": "stale"}

    # Set running if queued.
    if run.status == "queued":
        run.status = "running"
        db.commit()

    # Pre-check iteration cap before invoking graph.
    if run.iterations >= app_settings.workflow_max_iterations:
        run.status, run.finished_at = "failed", utcnow()
        run.state_summary = {"phase": "failed", "error": "Max iterations exceeded"}
        db.commit()
        return {"status": "failed", "error": "Max iterations exceeded"}

    assessment = db.get(Assessment, run.assessment_id)
    product = db.get(Product, run.product_id)
    if assessment is None or product is None:
        run.status, run.finished_at = "failed", utcnow()
        db.commit()
        return {"status": "failed", "error": "Assessment or product not found."}

    graph = build_graph(get_checkpointer())
    config = {"configurable": {"thread_id": run_id}}
    if fragment:
        # Resume from checkpoint with the new fragment as input.
        result = graph.invoke(fragment, config=config)
    else:
        # Initial invoke or continue from checkpoint without new input.
        result = graph.invoke(None, config=config)

    phase = result.get("phase")
    iterations = result.get("iterations") or 0
    run.iterations = iterations
    if iterations > app_settings.workflow_max_iterations:
        run.status, run.finished_at = "failed", utcnow()
        run.state_summary = {"phase": "failed", "error": "Max iterations exceeded"}
        db.commit()
        return {"status": "failed", "error": "Max iterations exceeded"}

    run.state_summary = _summary(result)
    run.iterations = iterations
    # Phase 3 nodes don't interrupt yet — this is a no-op until Phase 5.
    if phase == "done":
        run.status, run.finished_at = "completed", utcnow()
    elif phase == "failed":
        run.status, run.finished_at = "failed", utcnow()
    else:
        run.status = "paused"
    db.commit()
    return {"status": run.status, "phase": phase}


def cancel(db: Session, run_id: str, user_id: str) -> dict[str, Any]:
    """Cancel a workflow run. Idempotent."""
    run = db.get(AgentWorkflowRun, run_id)
    if run is None or run.status in FINAL:
        return {"status": "skipped"}
    run.status, run.finished_at = "cancelled", utcnow()
    db.commit()
    return {"status": "cancelled"}


def reconcile_workflows(db: Session) -> None:
    """On startup, recover workflow runs that were running or paused but whose job is gone.
    Same pattern as jobs._recover: re-enqueue workflow.advance up to N attempts, then fail."""
    from app.models import Job

    max_attempts = app_settings.workflow_resume_max_attempts
    for run in db.scalars(select(AgentWorkflowRun).where(AgentWorkflowRun.status.in_(("running", "paused")))):
        if run.job_id:
            job = db.get(Job, run.job_id)
            if job is not None and job.status == "running":
                # Job still alive — don't touch.
                continue
        if run.iterations >= max_attempts:
            run.status, run.finished_at = "failed", utcnow()
            run.state_summary = {"phase": "failed", "error": "Exceeded max resume attempts"}
        else:
            run.status = "queued"
            run.job_id = None
            jobs.enqueue(db, "workflow.advance", run.owner_id, run.product_id, {"workflow_run_id": run.id})
        db.commit()


# ── Job handlers ─────────────────────────────────────────────────────────────


@jobs.handler("workflow.advance")
def _handle_advance(db: Session, job: jobs.Job) -> None:
    jobs.check_cancel(db, job)
    run_id = job.payload.get("workflow_run_id")
    if not run_id:
        raise ValueError("Missing workflow_run_id")
    advance(db, run_id)


@jobs.handler("workflow.resume")
def _handle_resume(db: Session, job: jobs.Job) -> None:
    jobs.check_cancel(db, job)
    run_id = job.payload.get("workflow_run_id")
    kind = job.payload.get("kind")
    ref = job.payload.get("ref")
    if not run_id or not kind or not ref:
        raise ValueError("Missing workflow_run_id, kind or ref")
    advance(db, run_id, fragment={"kind": kind, "ref": ref})

