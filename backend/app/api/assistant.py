"""Application-wide NLP AI Assistant for AgnoGuard.

Inspects live workflow runs, execution events, check blockers, findings, product
source issues, and backend logs, then uses the configured LLM (e.g. Google Gemini)
to explain what happened and how to fix it in plain, natural English.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from .. import ai_client, ai_settings
from ..config import BACKEND_DIR
from ..db import get_db
from ..models import (
    AgentWorkflowRun,
    Assessment,
    ExecutionEvent,
    Product,
    TestRun,
)
from ..assistant_facts import plain_facts
from ..products.service import capabilities
from ..sandbox.service import build_blocker, build_state
from ..security import User, current_user
from ..testing.redact import redact

log = logging.getLogger(__name__)
router = APIRouter(prefix="/assistant", tags=["assistant"])


class ChatTurn(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: str = Field(..., min_length=1, max_length=4000)


class AssistantChatIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=16)
    product_id: str | None = Field(default=None, alias="productId")
    assessment_id: str | None = Field(default=None, alias="assessmentId")
    workflow_run_id: str | None = Field(default=None, alias="workflowRunId")

    model_config = {"populate_by_name": True}


def _tail_backend_log(lines: int = 30, scope_ids: list[str] | None = None) -> str:
    log_path = BACKEND_DIR / "backend.log"
    if not log_path.is_file():
        return ""
    try:
        raw = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
        interesting = [
            ln for ln in raw
            if any(tok in ln for tok in ("ERROR", "Exception", "Traceback", "404", "500", "503", "ValidationError", "failed", "blocked"))
        ]
        if scope_ids is not None:  # an empty scope means nothing, never everything
            interesting = [ln for ln in interesting if any(sid in ln for sid in scope_ids if sid)]
        return redact("\n".join(interesting[-8:]), limit=1000)
    except OSError:
        return ""


def _gather_context(
    db: Session,
    user: User,
    product_id: str | None = None,
    assessment_id: str | None = None,
    workflow_run_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Collect live workspace telemetry scoped to the authenticated user."""
    run: AgentWorkflowRun | None = None
    if workflow_run_id:
        run = db.get(AgentWorkflowRun, workflow_run_id)
        if run and run.owner_id != user.id and user.role != "admin":
            run = None

    assessment: Assessment | None = None
    if assessment_id:
        assessment = db.get(Assessment, assessment_id)
    elif run:
        assessment = db.get(Assessment, run.assessment_id)

    product: Product | None = None
    if product_id:
        product = db.get(Product, product_id)
    elif assessment:
        product = db.get(Product, assessment.product_id)
    elif run:
        product = db.get(Product, run.product_id)

    if product and product.owner_id != user.id and user.role != "admin":
        product = None
        assessment = None
        run = None

    if product is None:
        product = db.scalars(
            select(Product).where(Product.owner_id == user.id).order_by(desc(Product.updated_at))
        ).first()

    if run is None:
        q = select(AgentWorkflowRun).where(AgentWorkflowRun.owner_id == user.id)
        if product:
            q = q.where(AgentWorkflowRun.product_id == product.id)
        run = db.scalars(q.order_by(desc(AgentWorkflowRun.created_at))).first()

    if assessment is None and run is not None:
        assessment = db.get(Assessment, run.assessment_id)

    checks_data: list[dict[str, Any]] = []
    findings_data: list[dict[str, Any]] = []
    state_summary = (run.state_summary or {}) if run else {}
    raw_checks = state_summary.get("checks")
    if isinstance(raw_checks, dict):
        checks_data = [
            {
                "capability": c.get("capability") or k,
                "status": c.get("status"),
                "outcome": c.get("outcome"),
                "detail": c.get("detail"),
                "error": c.get("error"),
            }
            for k, c in raw_checks.items()
            if isinstance(c, dict)
        ]
    elif isinstance(raw_checks, list):
        checks_data = [c for c in raw_checks if isinstance(c, dict)]

    raw_findings = state_summary.get("findings") or []
    if isinstance(raw_findings, list):
        findings_data = [
            {
                "severity": f.get("severity"),
                "source": f.get("source"),
                "title": f.get("title"),
                "description": str(f.get("description") or "")[:300],
            }
            for f in raw_findings[:10]
            if isinstance(f, dict)
        ]

    if not checks_data and product:
        recent_runs = db.scalars(
            select(TestRun).where(TestRun.product_id == product.id).order_by(desc(TestRun.created_at)).limit(5)
        ).all()
        checks_data = [
            {
                "capability": tr.capability,
                "status": tr.status,
                "outcome": tr.status,
                "detail": tr.summary.get("detail") if isinstance(tr.summary, dict) else None,
                "error": tr.error,
            }
            for tr in recent_runs
        ]

    events_data: list[dict[str, Any]] = []
    if run:
        evts = db.scalars(
            select(ExecutionEvent)
            .where(ExecutionEvent.workflow_run_id == run.id)
            .order_by(desc(ExecutionEvent.id))
            .limit(12)
        ).all()
        events_data = [
            {
                "agent": e.agent_id,
                "type": e.event_type,
                "status": e.status,
                "severity": e.severity,
                "details": e.details,
            }
            for e in reversed(evts)
        ]

    failed_or_blocked = [
        c for c in checks_data if c.get("status") in ("failed", "blocked") or c.get("outcome") in ("not-run", "not-passed")
    ]
    error_events = [
        e for e in events_data if e.get("severity") in ("error", "warning") or e.get("status") in ("failed", "blocked")
    ]

    configured = bool(ai_settings.get_api_key())
    summary = {
        "ai": {
            "provider": ai_settings.get_provider(),
            "model": ai_settings.get_model(),
            "configured": configured,
            "connected": configured,
            "statusReason": None if configured else "No AGNOGUARD_AI_API_KEY configured in backend/.env",
        },
        "product": {
            "id": product.id,
            "name": product.name,
            "sourceType": product.source_type,
            "status": product.status,
            "statusDetail": product.status_detail,
            "applicationType": (product.discovery or {}).get("applicationType"),
            "isMobile": (product.discovery or {}).get("applicationType") in ("mobile-app", "mobile-artifact") or bool((product.discovery or {}).get("hybrid")),
            "hasFrontend": (product.discovery or {}).get("hasFrontend"),
            "hasBackend": (product.discovery or {}).get("hasBackend"),
            "architectureScope": (product.discovery or {}).get("architectureScope"),
            "sourceIssues": (product.discovery or {}).get("sourceIssues") or [],
            # Build first, then test: the real state of the build, and why each check can't run yet.
            "build": {
                "state": build_state(product),
                "reason": build_blocker(product),
                "sandboxStatus": product.sandbox.status if product.sandbox else None,
                "sandboxDetail": product.sandbox.detail if product.sandbox else None,
                "hybridApp": (product.discovery or {}).get("hybrid"),
            },
            "checkAvailability": [{"check": c["key"], "status": c["status"], "reason": c["reason"]} for c in capabilities(product)],
            **_plain_facts(db, product),
        } if product else None,
        "latestRun": {
            "workflowRunId": run.id,
            "assessmentId": assessment.id if assessment else None,
            "status": run.status,
            "currentStage": (run.state_summary or {}).get("currentStage"),
            "pendingApprovalsCount": len((run.state_summary or {}).get("pendingApprovals") or []),
            "verdict": state_summary.get("verdict") or (assessment.verdict if assessment else None),
            "verdictReason": state_summary.get("verdictReason"),
            "blockedOrFailedChecks": len(failed_or_blocked),
            "errorEventsCount": len(error_events),
        } if run else None,
    }

    scope_ids = [x for x in (product.id if product else None, run.id if run else None, assessment.id if assessment else None) if x]
    telemetry = {
        "ai": summary["ai"],
        "platformCapabilities": {
            "orchestration": "LangGraph state machine (QA, Security, DevOps, Evidence Auditor, Policy Engine)",
            "qaTools": ["pytest", "schemathesis", "playwright", "locust", "mobile_ui_adapter (Maestro + Android Emulator)"],
            "securityTools": ["semgrep", "gitleaks", "osv-scanner", "trivy", "hadolint", "owasp-zap", "mobile_security"],
            "devopsTools": ["docker-sandbox", "deployment-ops"],
            "database": "PostgreSQL / SQLite",
        },
        "product": summary["product"],
        "run": summary["latestRun"],
        "checks": checks_data,
        "findings": findings_data,
        "recentEvents": events_data,
        "backendLogErrors": _tail_backend_log(scope_ids=scope_ids),
    }
    return summary, telemetry


def _plain_facts(db: Session, product: Any) -> dict[str, Any]:
    try:
        return plain_facts(db, product)
    except Exception:  # the assistant still answers, without these facts
        log.exception("Could not build the assistant's testing facts")
        return {}


def _build_suggestions(telemetry: dict[str, Any], llm_connected: bool, last_question: str) -> list[str]:
    """Generate 3 relevant follow-up questions for every user turn."""
    suggestions: list[str] = []
    q_lower = last_question.lower()

    if not llm_connected:
        suggestions.append("How do I connect my LLM API key in backend/.env?")

    checks = telemetry.get("checks") or []
    blocked = [c for c in checks if c.get("status") in ("failed", "blocked") or c.get("outcome") == "not-run"]
    if blocked:
        cap = blocked[0].get("capability") or "blocked check"
        if "fix" not in q_lower and cap not in q_lower:
            suggestions.append(f"How do I fix the blocked '{cap}' check?")
        else:
            suggestions.append("What did the checks that actually ran find?")

    prod = telemetry.get("product") or {}
    if prod.get("sourceIssues"):
        suggestions.append("What is wrong with my uploaded file or repository source?")

    if telemetry.get("findings"):
        suggestions.append("Which findings should I fix first and why?")

    if telemetry.get("backendLogErrors") and "log" not in q_lower:
        suggestions.append("Explain the latest backend log errors")

    defaults = [
        "Walk me through what happened step-by-step in this run",
        "What is needed to get a GO verdict?",
        "Summarize the current product and test readiness",
    ]
    for d in defaults:
        if len(suggestions) >= 3:
            break
        if d.lower() not in q_lower and d not in suggestions:
            suggestions.append(d)
    return suggestions[:3]


def _fallback_nlp_reply(user_message: str, telemetry: dict[str, Any], reason: str) -> str:
    """Plain-English diagnostic fallback if the LLM is unreachable."""
    lines = [
        f"⚠️ **LLM Not Connected** ({reason}).",
        "Showing a direct summary from your live AgnoGuard telemetry instead:\n",
    ]
    run = telemetry.get("run")
    prod = telemetry.get("product")
    if prod:
        lines.append(f"**Product:** `{prod['name']}` ({prod['sourceType']}, status: `{prod['status']}`)")
        if prod.get("statusDetail"):
            lines.append(f"- Source note: {prod['statusDetail']}")
        for iss in prod.get("sourceIssues") or []:
            lines.append(f"- Upload/Source issue: **{iss.get('title')}** — {iss.get('detail')}")
    if run:
        lines.append(f"\n**Latest Workflow (`{run['workflowRunId']}`):** `{run['status']}` · Stage: `{run.get('currentStage')}`")
        if run.get("verdictReason"):
            lines.append(f"- Verdict: **{run.get('verdict')}** — {run.get('verdictReason')}")
    bad_checks = [c for c in telemetry.get("checks") or [] if c.get("status") in ("failed", "blocked") or c.get("outcome") == "not-run"]
    if bad_checks:
        lines.append("\n**Blocked / Failed Checks:**")
        for c in bad_checks:
            lines.append(f"- `{c['capability']}` ({c['status']}): {c.get('error') or c.get('detail') or 'No detail recorded'}")
    if telemetry.get("backendLogErrors"):
        lines.append(f"\n**Recent Backend Log Alerts:**\n```\n{telemetry['backendLogErrors'][:800]}\n```")
    if not prod and not run:
        lines.append("No products or workflow runs were found yet. Upload a project or link a GitHub repository to begin.")
    return "\n".join(lines)


@router.get("/context")
def get_assistant_context(
    product_id: str | None = None,
    assessment_id: str | None = None,
    workflow_run_id: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    summary, _ = _gather_context(db, user, product_id, assessment_id, workflow_run_id)
    return summary


@router.post("/chat")
def assistant_chat(
    body: AssistantChatIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    summary, telemetry = _gather_context(
        db,
        user,
        body.product_id,
        body.assessment_id,
        body.workflow_run_id,
    )

    prod = summary.get("product") or {}
    project_scope_line = (
        f"- PROJECT SCOPE: Answer ONLY for the active project '{prod.get('name')}' (ID: {prod.get('id')}). "
        "Never mention or mix data from any other project.\n"
        if prod.get("id")
        else ""
    )

    system_prompt = (
        "You are AgnoGuard AI, an executive-grade DevSecOps & QA Diagnostic Assistant built into AgnoGuard.\n"
        "Your job is to answer whatever the user asks about AgnoGuard, their active project, workflow runs, "
        "errors, blockers, or tools in clear, simple, plain English.\n\n"
        "STRICT ANTI-HALLUCINATION & PROJECT SCOPING RULES:\n"
        f"{project_scope_line}"
        "- NEVER invent, guess, or fabricate data, file names, endpoints, test counts, findings, or stack details.\n"
        "- ONLY state facts, counts, checks, tools, findings, and errors present in the Live AgnoGuard Telemetry JSON below.\n"
        "- If run.status is 'completed' or 'failed', do NOT say it is 'currently awaiting approval' (even if an earlier approval event appears in recentEvents); only say it awaits approval if run.pendingApprovalsCount > 0.\n"
        "- If a check has not run yet, a tool was not used, or a value is missing/null, explicitly say 'Not run yet' or 'Not recorded in telemetry'.\n"
        "- When explaining an error, blocker, or INCONCLUSIVE verdict, structure your answer cleanly with:\n"
        "  1. **What Happened**\n"
        "  2. **Root Cause**\n"
        "  3. **How to Fix It**\n"
        "- BUILD FIRST, THEN TEST: nothing is tested until the app is built. Read product.build.state: 'building' means the build is in progress and testing starts when it finishes; "
        "'failed' means the build failed (give product.build.sandboxDetail and the reason); 'waiting' means it has not been built yet (product.build.reason says what to do); "
        "'built' or 'not-needed' means checks may run. product.checkAvailability says why each check can or cannot run. Never describe a check as running if its status is not 'ready'.\n"
        "- WAITING FOR INPUT: a run whose status is 'needs-input' stopped because the app asked for a sign-in, a one-time code or a CAPTCHA. It is not blocked, not failed and not passed: "
        "it is saved and continues where it stopped. Tell the user to answer the 'waiting for you' card on the product page (enter a test account, use the saved test login, or skip the step). "
        "Never call such a check passed.\n"
        "- HOW MUCH WAS TESTED (use product.answer, product.verdict and product.latestRuns as the truth): a run's runStatus 'completed' only means the tool finished, NOT that the app was tested. "
        "Say how it ended using latestRuns[].outcome only: Passed, Failed, Inconclusive or Partially tested. Never say a check 'finished successfully' or 'completed successfully' unless its outcome is Passed. "
        "For Partially tested or Inconclusive, say exactly what coverage.screensOpened and coverage.notTested say: which screens were opened, which were not, and why (for example guided tests that ran 0 of N, a sign-in that was in the way). "
        "If coverage.guidedTests shows ran 0, say the guided tests did not run and give the reason shown; do not say the journeys were tested. "
        "Give the verdict as product.verdict.value and explain it only with product.verdict.reasons; never name a missing API file as the cause of a verdict unless those reasons say so. "
        "A mobile app with no OpenAPI file is normal: that check does not apply, it is not a fault — never describe a mobile-app or mobile-artifact as a 'frontend-only application'. When product.answer.notTested lists what was not tested, repeat it in plain words and give its fix.\n"
        "- PLATFORM FACTS: A hybrid app (product.build.hybridApp, e.g. Capacitor/Ionic) is one web app packed as a mobile app: its web part is built in Docker and its UI is tested in a browser. "
        "Its Android part is only tested on the Android Emulator (Maestro) when an APK exists; AgnoGuard does not build an APK from source yet. "
        "An uploaded .apk is already built and is UI-tested on the emulator; .aab and iOS (.ipa) apps can't be UI-tested here. The emulator runs hidden and is wiped after each test, so there is no live emulator view, only a screenshot and log afterwards. "
        "Mobile backend APIs require a Live URL + Schemathesis. WinRAR (.rar) is unsupported (use .zip). "
        "Target unreachable means Sandbox is stopped/not started, Live URL is missing, or app binds 127.0.0.1 instead of 0.0.0.0 in Docker.\n"
        "- Keep explanations concise, accurate, and grounded 100% in what we actually did and use."
    )

    history_text = ""
    if body.history:
        recent_turns = body.history[-4:]
        history_text = "Recent conversation:\n" + "\n".join(
            f"{t.role.upper()}: {t.content[:400]}" for t in recent_turns
        ) + "\n\n"

    telemetry_json = redact(json.dumps(telemetry, separators=(",", ":"), default=str), limit=3000)
    user_prompt = (
        f"Live AgnoGuard Telemetry:\n{telemetry_json}\n\n"
        f"{history_text}"
        f"User Question: {body.message}"
    )

    provider = ai_settings.get_provider()
    model = ai_settings.get_model()
    llm_connected = False
    llm_error: str | None = None

    if not ai_settings.get_api_key():
        llm_error = "No AI API key configured in backend/.env (set AGNOGUARD_AI_API_KEY)."
        reply = _fallback_nlp_reply(body.message, telemetry, llm_error)
    else:
        try:
            reply, _usage = ai_client.chat(system_prompt, user_prompt, max_tokens=400, timeout_s=25)
            llm_connected = True
        except Exception as exc:
            log.warning("Assistant LLM call failed: %s", exc)
            llm_error = str(exc)
            reply = _fallback_nlp_reply(body.message, telemetry, llm_error)

    summary["ai"]["connected"] = llm_connected
    if llm_error:
        summary["ai"]["statusReason"] = llm_error

    return {
        "reply": reply,
        "provider": provider,
        "model": model,
        "llmConnected": llm_connected,
        "llmError": llm_error,
        "suggestions": _build_suggestions(telemetry, llm_connected, body.message),
        "context": summary,
    }
