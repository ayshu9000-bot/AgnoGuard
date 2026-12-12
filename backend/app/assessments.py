"""Assessments: what the owner asked to check, and where each check stands.

States are derived from real product and run data every time they are read. Nothing here
claims a check passed: checks that can't run yet are reported as blocked or skipped.
"""

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import guidance, product_settings, workflows
from .products import mobile
from .models import Assessment, Product, TestResult, TestRun

CHECKS: dict[str, tuple[str, str]] = {
    # key: (label, group)
    "ui": ("UI", "testing"),
    "api": ("API", "testing"),
    "performance": ("Performance", "testing"),
    "security": ("Security", "security"),
    "deployment": ("Deployment", "deployment"),
}
CHECK_ORDER = list(CHECKS)

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_NOT_BUILT = "Not available yet"
_RUN_STATE = {"queued": "running", "running": "running", "completed": "done", "error": "failed", "blocked": "blocked", "cancelled": "cancelled", "needs-input": "needs-input"}
_FINISHED = {"done", "failed", "skipped", "cancelled"}


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def normalize_checks(checks: list[str]) -> list[str]:
    picked = {c.strip().lower() for c in checks if c and c.strip()}
    unknown = picked - set(CHECKS)
    if unknown:
        raise ValueError(f"Unknown check: {sorted(unknown)[0]}")
    if not picked:
        raise ValueError("Pick at least one check.")
    return [c for c in CHECK_ORDER if c in picked]


def normalize_email(email: str) -> str:
    value = email.strip().lower()
    if len(value) > 254 or not _EMAIL.match(value):
        raise ValueError("Enter a valid email address.")
    return value


def create(db: Session, product: Product, checks: list[str], owner_email: str, user_id: str) -> Assessment:
    assessment = Assessment(product_id=product.id, checks=checks, owner_email=owner_email, owner_id=user_id)
    db.add(assessment)
    db.commit()
    return assessment


def bulk(db: Session) -> dict[str, Any]:
    """What prefetch() loaded for this session, or an empty dict."""
    return db.info.get("bulk") or {}


def prefetch(db: Session, product_ids: list[str], assessment_ids: list[str] | None = None) -> None:
    """Load what describe() reads for many products in four queries instead of four per product.
    The result lives in this session only: call release() when the list has been built."""
    from collections import defaultdict  # noqa: PLC0415

    from . import reports  # noqa: PLC0415 - reports builds on this module

    latest_of: dict[str, Assessment] = {}
    if assessment_ids is None:
        for a in db.scalars(select(Assessment).where(Assessment.product_id.in_(product_ids)).order_by(Assessment.created_at.desc())):
            latest_of.setdefault(a.product_id, a)
    ids = assessment_ids if assessment_ids is not None else [a.id for a in latest_of.values()]
    runs: dict[str, list[TestRun]] = defaultdict(list)
    for r in db.scalars(select(TestRun).where(TestRun.assessment_id.in_(ids)).order_by(TestRun.created_at.desc())):
        runs[r.assessment_id].append(r)
    newest_report: dict[str, Any] = {}
    for rep in db.scalars(select(reports.Report).where(reports.Report.assessment_id.in_(ids)).order_by(reports.Report.version.desc())):
        newest_report.setdefault(rep.assessment_id, rep)
    login: dict[str, list[Any]] = defaultdict(list)
    for row in product_settings.rows_for(db, product_ids, "login"):
        login[row.product_id].append(row)
    db.info["bulk"] = {"assessment": latest_of, "runs": runs, "report": newest_report, "login": login, "assessment_ids": set(ids), "product_ids": set(product_ids)}


def release(db: Session) -> None:
    db.info.pop("bulk", None)


def latest(db: Session, product_id: str) -> Assessment | None:
    if (cached := bulk(db)) and product_id in cached["product_ids"] and product_id in cached["assessment"]:
        return cached["assessment"][product_id]
    return db.scalars(
        select(Assessment).where(Assessment.product_id == product_id).order_by(Assessment.created_at.desc()).limit(1)
    ).first()


def _why_text(product: Product, status: str, reason: str | None) -> str | None:
    """The check's reason, plus why the app is stopped when that is the reason (e.g. its idle timer ran out)."""
    sb = product.sandbox
    if status == "blocked" and reason == "Needs sandbox or live URL" and sb is not None and sb.status == "stopped" and sb.detail:
        return f"{reason} | {sb.detail}"
    return reason


def _undecided_parts(db: Session, run: TestRun) -> list[dict[str, str]]:
    """The parts of a finished run that could not be decided (blocked, error, inconclusive), e.g. the pages behind a sign-in."""
    rows = db.execute(
        select(TestResult.name, TestResult.description).where(TestResult.run_id == run.id, TestResult.status.in_(("blocked", "inconclusive"))).limit(5)
    ).all()
    return [{"name": n, "description": " ".join((d or "").replace("\n- ", " ").split()[:110])} for n, d in rows]


def _check_state(key: str, product: Product, run: TestRun | None) -> tuple[str, str | None]:
    d = product.discovery or {}
    app_type = d.get("applicationType")
    is_library = app_type in ("library", "desktop")  # nothing serves web requests
    no_server = "Desktop app · no web server" if app_type == "desktop" else "No web server"
    sb = product.sandbox

    if product.status in ("queued", "processing"):
        return "waiting", "Waiting for analysis"
    if product.status == "failed":
        return "blocked", "Source failed"

    if key == "ui" and app_type == "backend-api" and not is_library:
        return "skipped", "No web UI"
    if app_type in mobile.MOBILE_TYPES and key in ("ui", "deployment") and not (key == "ui" and mobile.web_part(d)):
        if key == "ui" and (why := mobile.android_ui_blocker(product.source_type, d)):
            return "skipped", why
        if run is not None:
            return _RUN_STATE.get(run.status, "blocked"), run.status_detail
        return ("ready", None) if product.source_root else ("blocked", "No source")
    if key == "deployment":
        if is_library:
            return "skipped", no_server
        if run is not None:
            return _RUN_STATE.get(run.status, "blocked"), run.status_detail
        return ("ready", None) if product.source_root else ("blocked", "No source")
    if key in ("ui", "api", "performance"):
        if is_library:
            return "skipped", no_server
        if run is not None:
            return _RUN_STATE.get(run.status, "blocked"), run.status_detail
        live = product.target_url and product.target_authorized_at
        if live and product.target_environment == "production":
            # Production: read-only checks may run, started by hand; load tests never.
            if key == "performance":
                return "blocked", "Production: load tests are not allowed"
            return "ready", PRODUCTION_MANUAL
        if live or (sb and sb.status == "running"):
            return "ready", None
        if sb and sb.status in ("building", "starting"):
            return "waiting", "Waiting for sandbox"
        if app_type in mobile.MOBILE_TYPES and key in ("api", "performance"):
            return "skipped", "Mobile app has no live backend URL configured; add a Live URL in Target to test backend APIs or load."
        return "blocked", "Needs sandbox or live URL"
    # Security scans read the source, so they apply to every product, including libraries and desktop apps.
    if run is not None:
        return _RUN_STATE.get(run.status, "blocked"), run.status_detail
    return ("ready", None) if product.source_root else ("blocked", "No source")


def report_of(db: Session, assessment: Assessment) -> dict[str, Any] | None:
    """This assessment's latest report, whether or not it is the product's newest assessment."""
    return _report_info(db, assessment)[0]


def _report_info(db: Session, assessment: Assessment) -> tuple[dict[str, Any] | None, bool]:
    """The latest report (or None) and whether a person ended the assessment with "Finish now"."""
    from . import reports  # late import: reports builds on this module

    r = reports.latest(db, assessment.id)
    if r is None:
        return None, False
    info = {
        "id": r.id,
        "version": r.version,
        "status": r.status,
        "verdict": r.verdict,
        "reasons": (r.data or {}).get("reasons", []),
        "files": [{k: f.get(k) for k in ("kind", "label", "bytes", "sha256")} for f in r.files],
        "pdf_error": r.pdf_error,
        "error": r.error,
        "created_at": _utc(r.created_at),
        "current": r.status == "done" and assessment.verdict is not None,
    }
    return info, reports.is_stopped(db, assessment.id)


PRODUCTION_MANUAL = "Production: read-only. Start it by hand."


def describe(db: Session, product: Product, assessment: Assessment, with_report: bool = True) -> dict[str, Any]:
    loaded = bulk(db)
    cached = loaded.get("runs") if assessment.id in loaded.get("assessment_ids", ()) else None  # anything not loaded is read normally
    runs = cached.get(assessment.id, []) if cached is not None else db.scalars(
        select(TestRun).where(TestRun.assessment_id == assessment.id).order_by(TestRun.created_at.desc())
    ).all()
    latest_run: dict[str, TestRun] = {}
    for r in runs:
        latest_run.setdefault(r.capability, r)

    wf = {s["capability"]: s for s in workflows.plan(db, assessment, latest_run)}
    checks = []
    for key in assessment.checks:
        label, group = CHECKS[key]
        run = latest_run.get(key)
        status, reason = _check_state(key, product, run)
        partial = _undecided_parts(db, run) if (status == "done" and run is not None and with_report) else None
        step = wf.get(key)
        if run is None and product.status == "ready" and step and step["next"] in ("skip", "wait"):
            # The workflow decides first: turned off or condition not met = skipped; condition pending = waiting.
            status, reason = ("skipped" if step["next"] == "skip" else "waiting"), step["reason"]
        checks.append({"key": key, "label": label, "group": group, "status": status, "reason": reason, "run_id": run.id if run else None,
                       "guidance": guidance.explain(key, status, _why_text(product, status, reason), run, partial) if with_report else None})  # fmt: skip

    states = [c["status"] for c in checks]
    report, stopped = _report_info(db, assessment) if with_report else (None, False)
    if product.status in ("queued", "processing"):
        overall = "preparing"
    elif "running" in states:
        overall = "running"
    elif all(s in _FINISHED for s in states) or stopped:
        overall = "complete"
    else:
        overall = "needs-action"

    steps = _steps(product, states, needs_app=any(c["key"] in _RUNTIME and c["status"] != "skipped" for c in checks), report=report, stopped=stopped)
    nxt = _next(product, checks, steps, _ai_title(db, product)) if with_report else {"message": "", "tone": "info"}
    # The verdict becomes the message once there's nothing more useful to say. A failed build keeps
    # its own message (what to fix, the AI explanation); the report row still shows the verdict.
    build_failed = any(s["key"] == "build" and s["status"] == "failed" for s in steps)
    if with_report and "running" not in states and product.status == "ready" and not build_failed and not all(s == "skipped" for s in states):
        nxt = _report_next(report, assessment.verdict) or nxt
    plain: dict[str, Any] = {}
    if with_report:
        plain = {
            "answer": guidance.answer(checks, assessment.verdict, product.status == "ready"),
            "readiness": guidance.readiness(product, checks, steps, latest_run, product_settings.login_config(db, product.id) is not None),
        }
    return {
        **plain,
        "id": assessment.id,
        "status": overall,
        "verdict": assessment.verdict,
        "owner_email": assessment.owner_email,
        "created_at": _utc(assessment.created_at),
        "checks": checks,
        "steps": steps,
        "next": nxt,
        "report": report,
        "stopped": stopped,
        "workflow": [
            {
                "capability": s["capability"],
                "label": CHECKS[s["capability"]][0],
                "enabled": s["enabled"],
                "options": s["options"],
                "run_if": s.get("runIf"),
                "manual": workflows.needs_approval(s["capability"], s["options"]),
                "state": next(c["status"] for c in checks if c["key"] == s["capability"]),
                "reason": next(c["reason"] for c in checks if c["key"] == s["capability"]),
            }
            for s in workflows.steps_of(assessment)
            if s["capability"] in assessment.checks
        ],
    }


_VERDICT_TONE = {"pass": "success", "fail": "danger", "inconclusive": "warning"}


def _report_next(report: dict[str, Any] | None, verdict: str | None) -> dict[str, str] | None:
    if report is None:
        return None
    if report["status"] in ("waiting", "queued", "building"):
        return {"message": "Building the report…", "tone": "info"}
    if report["status"] == "failed":
        return {"message": "The report couldn't be built. Click Rebuild.", "tone": "danger"}
    if verdict is None:
        return None  # out of date: a run started after it
    why = report["reasons"][0] if report["reasons"] else ""
    return {"message": f"{verdict.upper()}. {why}".strip(), "tone": _VERDICT_TONE.get(verdict, "info")}


def _ai_title(db: Session, product: Product) -> str | None:
    """The AI explanation's one-line summary of the current sandbox failure, if there is one."""
    if not product.sandbox or product.sandbox.status != "failed":
        return None
    from .explain import latest  # late import: explain imports the job runner

    exp = latest(db, product.id)
    return exp.content.get("title") if exp and exp.status == "done" and exp.content else None


def _next(product: Product, checks: list[dict[str, Any]], steps: list[dict[str, Any]], ai_title: str | None = None) -> dict[str, str]:
    """One plain sentence: what is happening now, or what the user should do. Never silent."""

    def say(message: str, tone: str = "info") -> dict[str, str]:
        return {"message": message, "tone": tone}

    if product.status in ("queued", "processing"):
        return say(f"{product.status_detail or 'Preparing'} the source…")
    if product.status == "failed":
        again = "Fix the repository or link" if product.source_type == "github" else "Fix the file"
        return say(f"Couldn't use the source: {(product.status_detail or '').rstrip('.')}. {again}, then add the product again.", "danger")

    by = {c["key"]: c for c in checks}
    running = [c["label"] for c in checks if c["status"] == "running"]
    if running:
        return say(f"Running the {', '.join(running)} check{'s' if len(running) > 1 else ''}. This page updates by itself.")

    build = next(s for s in steps if s["key"] == "build")
    if build["status"] == "active":
        return say("Building and starting the app in the sandbox. Checks start by themselves when it's ready.")
    ready = [c["label"] for c in checks if c["status"] == "ready"]
    if ready:
        return say(f"Ready: click Run on {' and '.join(ready)}.")
    if build["status"] == "failed":
        if ai_title:
            return say(f"The app couldn't be built: {ai_title}. See the AI explanation on the Sandbox card.", "danger")
        return say(f"The app couldn't be started: {build['detail']}. Open Logs on the Sandbox card, or add a Live URL.", "danger")
    if build["status"] == "blocked":
        return say(f"{build['detail']}. Start Docker Desktop, then click Start on the Sandbox card. Or add a Live URL.", "warning")
    if any(c["status"] == "blocked" and c["reason"] == "Needs sandbox or live URL" for c in checks):
        sb = product.sandbox
        why = f" ({sb.detail})" if sb and sb.status == "stopped" and sb.detail else ""
        return say(f"The sandbox isn't running{why}. Click Start on the Sandbox card to continue.", "warning")

    failed = [c["label"] for c in checks if c["status"] == "failed"]
    if failed:
        return say(f"The {', '.join(failed)} check hit a tool error. Open the run for details, then run it again.", "danger")
    if all(c["status"] == "skipped" for c in checks):
        reason = checks[0]["reason"] if checks else "Nothing applies"
        return say(f"Nothing to test here: {reason}.", "warning")
    later = [c["label"] for c in checks if c["reason"] == _NOT_BUILT]
    done = [c for c in checks if c["status"] in ("done", "cancelled") or c["run_id"]]
    tail = f" {', '.join(later)} {'are' if len(later) > 1 else 'is'} not available yet." if later else ""
    if done:
        return say(f"Finished the checks that can run. Open each run below for results.{tail}", "success")
    blocked = [f"{c['label']}: {c['reason']}" for c in checks if c["status"] == "blocked" and c["key"] in by]
    return say("Nothing can run yet. " + "; ".join(blocked) + ".", "warning")


_RUNTIME = {"ui", "api", "performance"}  # checks that need the app running


def _report_step(report: dict[str, Any] | None, states: list[str]) -> dict[str, Any]:
    def step(status: str, detail: str | None) -> dict[str, Any]:
        return {"key": "report", "label": "Report", "status": status, "detail": detail}

    if report is None:
        return step("pending", "After the checks")
    if report["status"] in ("waiting", "queued", "building"):
        return step("active", "Building")
    if report["status"] == "failed":
        return step("failed", "Couldn't build")
    if "running" in states or not report["current"]:
        return step("pending", "Out of date")
    return step("done", (report["verdict"] or "").upper())


def _steps(product: Product, states: list[str], needs_app: bool = True, report: dict[str, Any] | None = None, stopped: bool = False) -> list[dict[str, Any]]:
    detail = product.status_detail or ""
    fetched = bool(product.source_root)

    def step(key: str, label: str, status: str, detail: str | None = None) -> dict[str, Any]:
        return {"key": key, "label": label, "status": status, "detail": detail}

    if product.status == "queued":
        fetch, analyse = step("fetch", "Fetch", "pending"), step("analyse", "Analyse", "pending")
    elif product.status == "processing":
        analysing = detail == "Analysing"
        fetch = step("fetch", "Fetch", "done" if analysing else "active", None if analysing else detail)
        analyse = step("analyse", "Analyse", "active" if analysing else "pending")
    elif product.status == "failed":
        fetch = step("fetch", "Fetch", "done" if fetched else "failed", None if fetched else product.status_detail)
        analyse = step("analyse", "Analyse", "failed" if fetched else "pending", product.status_detail if fetched else None)
    else:
        fetch, analyse = step("fetch", "Fetch", "done"), step("analyse", "Analyse", "done")

    ready = product.status == "ready"
    sb = product.sandbox
    if not ready:
        build = step("build", "Build", "pending")
    elif not needs_app:
        build = step("build", "Build", "skipped", "Not needed")
    elif product.target_url and product.target_authorized_at:
        build = step("build", "Build", "skipped", "Live URL used")
    elif sb and sb.status in ("building", "starting"):
        build = step("build", "Build", "active", sb.detail)
    elif sb and sb.status == "running":
        build = step("build", "Build", "done", "Running")
    elif sb and sb.status == "failed":
        build = step("build", "Build", "failed", sb.detail)
    else:
        from .sandbox import docker  # late import keeps this module light for tests

        available, why = docker.status()
        build = step("build", "Build", "pending", "Stopped" if sb else "Not started") if available else step("build", "Build", "blocked", why)

    if not ready:
        test = step("test", "Run checks", "pending")
    elif states and all(s == "skipped" for s in states):
        test = step("test", "Run checks", "skipped", "Nothing applies")
    elif "running" in states:
        test = step("test", "Run checks", "active")
    elif all(s in _FINISHED for s in states):
        test = step("test", "Run checks", "done")
    elif stopped:
        test = step("test", "Run checks", "done", "Finished early")
    elif "ready" in states:
        test = step("test", "Run checks", "pending", "Ready to run")
    else:
        test = step("test", "Run checks", "blocked", "Nothing can run yet")

    return [
        fetch,
        analyse,
        build,
        test,
        _report_step(report, states) if ready else step("report", "Report", "pending"),
        step("email", "Email", "pending", _NOT_BUILT),
    ]


# Legacy shape for the Overview's "Recent assessments" table.
_OVERVIEW_STATUS = {"preparing": "planning", "running": "running", "needs-action": "pending", "complete": "completed"}


def overview_row(db: Session, product: Product, assessment: Assessment) -> dict[str, Any]:
    info = describe(db, product, assessment)
    groups = {CHECKS[c][1] for c in assessment.checks}
    kind = "full" if len(groups) > 1 else {"testing": "testing", "security": "security", "deployment": "deployment_readiness"}[groups.pop()]
    created = info["created_at"]
    return {
        "id": assessment.id,
        "productId": product.id,
        "productName": product.name,
        "assessmentType": kind,
        "status": _OVERVIEW_STATUS[info["status"]],
        "createdAt": created,
        "startedAt": created,
        "completedAt": None,
        "verdict": assessment.verdict,
    }
