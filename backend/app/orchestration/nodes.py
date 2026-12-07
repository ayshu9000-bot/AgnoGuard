"""Deterministic workflow nodes — the skeleton every later phase builds on.

Every node reads the database through its own short session and returns a partial state update.
Nothing here starts checks, agents, approvals or reports: the graph decides, AgnoGuard executes.
Shadow and live runs share these nodes; only the executor differs (Phase 3+).
"""

import logging
from typing import Any

from sqlalchemy import func, select

from app import jobs, policy, workflows
from app.config import settings as app_settings
from app.db import SessionLocal
from app.models import AgentRun, AgentWorkflowRun, Assessment, Product, TestResult, TestRun, WorkflowApproval
from app.products.service import capabilities
from app.orchestration import approvals as approval_service

from .state import CheckState, PendingRef, WorkflowState

log = logging.getLogger(__name__)

_RUN_STATE = {"queued": "running", "running": "running", "completed": "done", "error": "failed", "blocked": "blocked", "cancelled": "cancelled", "needs-input": "waiting"}


def orchestrator_node(state: WorkflowState) -> dict[str, Any]:
    """Decide the intended check sequence from the assessment's workflow. Emits intents only —
    nothing is started here, in shadow or live mode."""
    with SessionLocal() as db:
        assessment = db.get(Assessment, state.assessment_id)
        product = db.get(Product, state.product_id)
        if assessment is None or product is None:
            return {"phase": "failed", "error": "Assessment or product not found."}

        caps = {c["key"]: c for c in capabilities(product)}
        check_states: dict[str, CheckState] = {}
        intents: list[dict[str, Any]] = []
        for step in workflows.steps_of(assessment):
            cap = step["capability"]
            if not step["enabled"]:
                check_states[cap] = CheckState(capability=cap, status="skipped", detail="Turned off")
                continue
            # Can't prove a step is safe? It needs approval — fail closed, same as the plan path.
            try:
                needs = workflows.needs_approval(cap, step.get("options") or {})
            except Exception:
                needs = True
            info = caps.get(cap, {})
            check_states[cap] = CheckState(
                capability=cap,
                status="waiting" if info.get("status") in ("needs-build", "needs-target", "needs-spec") else "planned",
                needs_approval=needs,
                detail=info.get("reason"),
            )
            intents.append({"kind": "run_check", "capability": cap, "options": dict(step.get("options") or {}), "needs_approval": needs})
        return {
            "phase": "execute",
            "check_states": check_states,
            "intents": intents,
            "notes": [f"Planned {len(intents)} check(s) from the assessment workflow."],
        }


def evaluate_node(state: WorkflowState) -> dict[str, Any]:
    """Snapshot where each check actually stands — reads only, writes nothing."""
    with SessionLocal() as db:
        assessment = db.get(Assessment, state.assessment_id)
        if assessment is None:
            return {"phase": "failed", "error": "Assessment not found."}
        runs = db.scalars(select(TestRun).where(TestRun.assessment_id == assessment.id).order_by(TestRun.created_at.desc())).all()
        latest: dict[str, TestRun] = {}
        for r in runs:
            latest.setdefault(r.capability, r)
        check_states = dict(state.check_states)
        for cap, cs in check_states.items():
            run = latest.get(cap)
            if run is None:
                continue
            cs.run_id = run.id
            cs.status = _RUN_STATE.get(run.status, "failed")
            cs.outcome = workflows.result_of(db, cap, run)
        return {"phase": "review", "check_states": check_states}


def governance_node(state: WorkflowState) -> dict[str, Any]:
    """Deterministic governance: call policy.decide and (in live mode) write the verdict and trigger reports.
    Shadow mode: preview only. No AI. Only path to assessment.verdict."""
    with SessionLocal() as db:
        assessment = db.get(Assessment, state.assessment_id)
        product = db.get(Product, state.product_id)
        if assessment is None or product is None:
            return {"phase": "failed", "error": "Assessment or product not found."}

        runs = {cap: db.get(TestRun, cs.run_id) for cap, cs in state.check_states.items() if cs.run_id}
        checks = []
        for step in workflows.steps_of(assessment):
            cap = step["capability"]
            run = runs.get(cap)
            results = list(db.scalars(select(TestResult).where(TestResult.run_id == run.id))) if run else []
            cs = state.check_states.get(cap)
            check_state = "skipped" if cs is not None and cs.status == "skipped" else "done"
            checks.append(policy.evaluate_check(cap, cap, check_state, cs.detail if cs else None, run, results, app_settings.policy_fail_severity))
        result = policy.decide(checks, app_settings.policy_fail_severity)

        # Live mode: write verdict and trigger report build.
        if state.mode == "langgraph":
            assessment.verdict = result.verdict
            db.commit()
            from app import reports

            reports.maybe_build_safely(db, product.id, state.owner_id)

        return {
            "phase": "done",
            "preview_verdict": result.verdict,
            "preview_reasons": result.reasons,
        }


def check_approvals_node(state: WorkflowState) -> dict[str, Any]:
    """Check if any check needs approval. If so, request approval and pause. Otherwise continue."""
    with SessionLocal() as db:
        run = db.get(AgentWorkflowRun, state.workflow_run_id)
        if run is None:
            return {"phase": "failed", "error": "Workflow run not found."}

        # Find the first check that needs approval and doesn't have one yet.
        for cap, cs in state.check_states.items():
            if cs.needs_approval and cs.run_id is None:
                # Check if there's already a pending approval for this.
                approvals = db.scalars(
                    select(WorkflowApproval).where(
                        WorkflowApproval.workflow_run_id == run.id,
                        WorkflowApproval.action == "run_check",
                        WorkflowApproval.decision == "pending",
                    )
                ).all()
                existing = next((a for a in approvals if a.subject.get("capability") == cap), None)
                if existing is None:
                    # Request approval.
                    subject = {"capability": cap, "options": {}, "assessment_id": state.assessment_id, "product_id": state.product_id}
                    approval = approval_service.request_approval(db, run.id, "run_check", subject, run.owner_id)
                    # Pause the workflow.
                    run.status = "paused"
                    run.awaiting = "approval"
                    run.awaiting_ref = approval.id
                    db.commit()
                    return {
                        "phase": "execute",
                        "pending": PendingRef(kind="approval", ref=approval.id),
                        "notes": [f"Approval requested for {cap}"],
                    }
                else:
                    # Already pending — pause and wait.
                    run.status = "paused"
                    run.awaiting = "approval"
                    run.awaiting_ref = existing.id
                    db.commit()
                    return {
                        "phase": "execute",
                        "pending": PendingRef(kind="approval", ref=existing.id),
                        "notes": [f"Waiting for approval for {cap}"],
                    }

        # No approvals needed — continue.
        return {"phase": "execute", "pending": None}


def reviewer_node(state: WorkflowState) -> dict[str, Any]:
    """Deterministic reviewer: cross-check lead recommendations against actual evidence.
    Strips anything unsupported. No AI."""
    notes = []
    # For Phase 6 skeleton: verify that every check with a run_id actually has results.
    with SessionLocal() as db:
        for cap, cs in state.check_states.items():
            if cs.run_id:
                run = db.get(TestRun, cs.run_id)
                if run is None:
                    notes.append(f"Reviewer: {cap} references missing run {cs.run_id}")
                    cs.status = "failed"
                    cs.outcome = "not-run"
                else:
                    result_count = db.scalar(select(func.count(TestResult.id)).where(TestResult.run_id == run.id))
                    if result_count == 0 and run.status == "completed":
                        notes.append(f"Reviewer: {cap} completed with no results")
                        cs.outcome = "not-passed"
    return {"phase": "audit", "notes": notes, "check_states": state.check_states}


def evidence_auditor_node(state: WorkflowState) -> dict[str, Any]:
    """Deterministic evidence auditor: verify every claimed result has a TestRun/TestResult.
    Flags gaps so governance sees them as incomplete. No AI."""
    evidence = []
    gaps = []
    with SessionLocal() as db:
        for cap, cs in state.check_states.items():
            if cs.run_id:
                run = db.get(TestRun, cs.run_id)
                if run:
                    evidence.append(f"test_run:{run.id}")
                    results = list(db.scalars(select(TestResult).where(TestResult.run_id == run.id)))
                    for r in results:
                        evidence.append(f"test_result:{r.id}")
                    if not results and run.status == "completed":
                        gaps.append(f"{cap}: completed run has no results")
            elif cs.status == "planned":
                gaps.append(f"{cap}: planned but never ran")
    return {
        "phase": "govern",
        "evidence": evidence,
        "notes": [f"Auditor: {len(evidence)} evidence items, {len(gaps)} gaps"] + gaps,
    }
