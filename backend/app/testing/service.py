"""Creates test runs, executes them on the job queue through adapters, and stores normalised results."""

import logging
import shutil
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import assessments, audit, product_settings, reports, workflows, workspace
from ..config import settings
from ..db import SessionLocal
from ..jobs import JobCancelled, enqueue, handler
from ..models import Job, Product, TestResult, TestRun, utcnow
from ..products.service import capabilities, effective_target, live_target
from ..security import User
from .adapters.base import Adapter, RunContext
from .adapters.deployment_adapter import DeploymentAdapter, DeploymentOptions
from .adapters.locust_adapter import LocustAdapter, PerformanceOptions
from .adapters.schemathesis_adapter import ApiTestOptions, SchemathesisAdapter
from .adapters.security_adapter import SecurityAdapter, SecurityOptions
from .adapters.ui_adapter import UiAdapter, UiTestOptions

log = logging.getLogger("agnoguard.testing")

ADAPTERS: dict[str, Adapter] = {"ui": UiAdapter(), "api": SchemathesisAdapter(), "performance": LocustAdapter(), "security": SecurityAdapter(), "deployment": DeploymentAdapter()}
OPTIONS: dict[str, type[BaseModel]] = {"ui": UiTestOptions, "api": ApiTestOptions, "performance": PerformanceOptions, "security": SecurityOptions, "deployment": DeploymentOptions}
APPROVAL_MESSAGE = {
    "api": "Approval required for state-changing requests.",
    "performance": "Approval required for high load.",
    "ui": "Approval required to submit forms.",
    "security": "Approval required.",
    "deployment": "Approval required.",
}
# Capability states from which a run may start. API testing may still discover a spec at runtime.
STARTABLE = {"api": {"ready", "needs-spec"}, "ui": {"ready"}, "performance": {"ready"}, "security": {"ready"}, "deployment": {"ready"}}
ACTIVE = ("queued", "running")


class RunRequestError(Exception):
    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


def create_run(db: Session, product: Product, capability: str, options: dict[str, Any], approved: bool, user: User) -> TestRun:
    if capability not in ADAPTERS:
        raise RunRequestError("Not available yet.")
    cap = next((c for c in capabilities(product) if c["key"] == capability), None)
    if cap is None or cap["status"] not in STARTABLE[capability]:
        raise RunRequestError(cap["reason"] if cap and cap["reason"] else "Not ready.")
    try:
        opts = OPTIONS[capability].model_validate(options)
    except ValidationError as exc:
        raise RunRequestError(exc.errors()[0]["msg"].replace("Value error, ", ""), 422) from exc
    except ValueError as exc:  # cross-field checks (e.g. total request rate)
        raise RunRequestError(str(exc), 422) from exc

    # Source scans need no running app. Only the scan of the running app (ZAP) needs a target.
    needs_target = capability != "security" or bool(getattr(opts, "web", False))
    target = effective_target(product)
    if needs_target and target is None:
        raise RunRequestError("Needs sandbox or live URL.")
    if needs_target and live_target(product) and product.target_environment == "production":
        raise RunRequestError("Not allowed on production targets.")
    if not needs_target:
        target = "source code"

    # API: state-changing methods. Performance: load above the normal limits.
    needs_approval = bool(opts.needs_approval()) if hasattr(opts, "needs_approval") else bool(getattr(opts, "allow_state_changing", False))
    if needs_approval and not approved:
        raise RunRequestError(APPROVAL_MESSAGE[capability], 422)

    busy = db.scalars(select(TestRun.id).where(TestRun.product_id == product.id, TestRun.capability == capability, TestRun.status.in_(ACTIVE))).first()
    if busy:
        raise RunRequestError("A run is already in progress.")

    current = assessments.latest(db, product.id)
    run = TestRun(
        product_id=product.id,
        assessment_id=current.id if current and capability in current.checks else None,
        capability=capability,
        target_url=target,
        options=opts.model_dump(by_alias=True),
        approved_by=user.id if needs_approval else None,
        owner_id=user.id,
        status="queued",
    )
    db.add(run)
    if run.assessment_id and current is not None:
        current.verdict = None  # results are changing; the next report sets it again
    db.commit()
    job = enqueue(db, "testing.run", user.id, product.id, {"runId": run.id})
    run.job_id = job.id
    db.commit()
    return run


AUTO_ORDER = workflows.DEFAULT_ORDER  # the default workflow; an assessment's own workflow can change it


def _auto_options() -> dict[str, dict[str, Any]]:
    """Options for automatic runs, from backend/.env. Validated like any run, so values above the
    no-approval limits are refused rather than run (auto-runs never carry an approval)."""
    return {
        "ui": {"maxPages": settings.auto_ui_pages, "journeys": settings.auto_ui_journeys, "maxJourneys": settings.auto_ui_journey_count},
        "api": {"maxSeconds": settings.auto_api_seconds},
        "performance": {"users": settings.auto_perf_users, "durationSeconds": settings.auto_perf_seconds},
        "deployment": {},
        "security": {"web": False},  # source scans only; the running-app scan is started by hand
    }


AUTO_OPTIONS: dict[str, dict[str, Any]] | None = None  # tests may override


def effective_options(capability: str, options: dict[str, Any]) -> dict[str, Any]:
    """What an automatic run of this step really uses: the .env defaults, then the step's own options."""
    return {**(AUTO_OPTIONS or _auto_options()).get(capability, {}), **options}


def autorun(db: Session, product: Product, user_id: str) -> TestRun | None:
    """Start the next check of the latest assessment once the app can be reached.

    Choosing an assessment type is the request to run its checks, so they start by themselves,
    with default settings only: API read-only, performance at normal load. Anything that needs
    approval (state-changing requests, high load) is never started automatically.
    One check at a time, so a load test doesn't disturb an API test. Each check runs once per
    assessment; "Run again" stays manual.
    """
    if not settings.auto_run_checks:
        return None
    current = assessments.latest(db, product.id)
    if current is None:
        return None
    if db.scalars(select(TestRun.id).where(TestRun.product_id == product.id, TestRun.status.in_(ACTIVE))).first():
        return None
    if reports.is_stopped(db, current.id):  # ended with "Finish now"
        return None
    info = assessments.describe(db, product, current)
    for step in workflows.plan(db, current):  # the assessment's workflow: order, on/off, conditions
        key = step["capability"]
        check = next((c for c in info["checks"] if c["key"] == key), None)
        if step["next"] != "go" or check is None or check["status"] != "ready" or check["run_id"]:
            continue
        if key == "security" and not settings.auto_security_scan:
            continue
        try:
            run = create_run(db, product, key, effective_options(key, step["options"]), False, User(id=user_id, display_name="AgnoGuard"))
        except RunRequestError as exc:
            log.info("Auto-run of %s skipped for %s: %s", key, product.id, exc)
            continue
        audit.record(db, user_id, "testing.run.auto", "test_run", run.id, {"capability": key, "target": run.target_url})
        return run
    return None


def autorun_safely(db: Session, product_id: str, user_id: str) -> None:
    """For hooks in other jobs: never let auto-run break the caller. When nothing more starts,
    the assessment has settled and its report is built."""
    try:
        product = db.get(Product, product_id)
        if product is not None:
            autorun(db, product, user_id)
    except Exception:
        log.exception("Auto-run failed for %s", product_id)
    reports.maybe_build_safely(db, product_id, user_id)


def cancel_run(db: Session, run: TestRun) -> None:
    if run.status not in ACTIVE:
        raise RunRequestError("Run is not active.")
    job = db.get(Job, run.job_id) if run.job_id else None
    if job:
        job.cancel_requested = True
    if run.status == "queued":
        run.status, run.status_detail, run.finished_at = "cancelled", "Cancelled", utcnow()
        if job and job.status == "queued":
            job.status, job.finished_at = "cancelled", utcnow()
    db.commit()


def stop_overdue_runs() -> int:
    """Backstop for every check: a run still going after AGNOGUARD_CHECK_TIMEOUT_MINUTES is told to
    stop (each tool also has its own, shorter limits). It ends as cancelled, never as passed."""
    from datetime import UTC, datetime, timedelta

    limit = datetime.now(UTC) - timedelta(minutes=settings.check_timeout_minutes)
    stopped = 0
    with SessionLocal() as db:
        for run in db.scalars(select(TestRun).where(TestRun.status == "running")):
            started = run.started_at.replace(tzinfo=UTC) if run.started_at and run.started_at.tzinfo is None else run.started_at
            job = db.get(Job, run.job_id) if run.job_id else None
            if started and started < limit and job is not None and not job.cancel_requested:
                job.cancel_requested = True
                run.status_detail = "Over the time limit · stopping"
                db.commit()
                audit.record(db, "system", "testing.run.timeout", "test_run", run.id, {"minutes": settings.check_timeout_minutes})
                stopped += 1
    return stopped


def _cancel_requested(job_id: str) -> bool:
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        return bool(job and job.cancel_requested)


def _progress(run_id: str, detail: str) -> None:
    with SessionLocal() as s:
        run = s.get(TestRun, run_id)
        if run is not None and run.status == "running":
            run.status_detail = detail[:500]
            s.commit()


def _sandbox_network(product: Product, target_url: str) -> tuple[str | None, str | None]:
    """For a run against the sandbox: the container a browser joins and the app's URL inside it.
    Live URLs (or a sandbox that can't be found) return (None, None): normal Docker network."""
    if live_target(product) or not product.sandbox or product.sandbox.url != target_url:
        return None, None
    from urllib.parse import urlparse

    from ..sandbox import docker

    port = urlparse(target_url).port
    try:
        found = docker.publisher_of(product.id, port) if port else None
    except Exception:  # Docker hiccup: fall back to the normal network
        log.warning("Couldn't find the sandbox network for %s", product.id, exc_info=True)
        found = None
    return (found[0], f"http://localhost:{found[1]}") if found else (None, None)


def _plan_hook(db: Session, run: TestRun) -> None:
    from .. import planner  # late import: the planner starts runs through this module

    planner.on_run_finished_safely(db, run)
    from ..orchestration import resume as _orchestrator  # late import: avoid cycles

    _orchestrator.on_test_run_finished_safely(db, run)


@handler("testing.run")
def execute(db: Session, job: Job) -> None:
    run = db.get(TestRun, job.payload["runId"])
    if run is None or run.status == "cancelled":
        return
    product = db.get(Product, run.product_id)
    if product is None:
        return

    # A re-queued run (after a restart) starts clean.
    db.execute(delete(TestResult).where(TestResult.run_id == run.id))
    run.status, run.status_detail, run.started_at, run.error = "running", "Running", utcnow(), None
    db.commit()

    adapter = ADAPTERS[run.capability]
    work = Path(tempfile.mkdtemp(prefix=f"agnoguard-{run.id}-"))
    try:
        root = workspace.product_dir(product.id) / product.source_root if product.source_root else None
        wants_network = run.capability == "ui" or (run.capability == "security" and bool(run.options.get("web")))
        network, inner_url = _sandbox_network(product, run.target_url) if wants_network else (None, None)
        ctx = RunContext(
            run_id=run.id,
            target_url=run.target_url,
            options=run.options,
            work_dir=work,
            product_root=root,
            discovery=product.discovery or {},
            should_cancel=lambda: _cancel_requested(job.id),
            headers=product_settings.values(db, product.id, "test"),
            secrets=product_settings.secret_values(db, product.id),
            product_id=product.id,
            target_kind="live" if live_target(product) else "sandbox",
            sandbox_network=network,
            sandbox_inner_url=inner_url,
            progress=lambda detail: _progress(run.id, detail),
        )
        outcome = adapter.run(ctx)
    except Exception:
        log.exception("Adapter crashed for run %s", run.id)
        run.status, run.status_detail, run.error, run.finished_at = "error", "Tool error", "The testing tool failed unexpectedly.", utcnow()
        db.commit()
        _plan_hook(db, run)
        reports.maybe_build_safely(db, product.id, run.owner_id)
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)

    hidden = product_settings.secret_values(db, product.id) + list(product_settings.values(db, product.id, "test").values())
    clean = lambda text: product_settings.redact_known(text, hidden) if text else text  # noqa: E731
    for r in outcome.results:
        r.description, r.expected, r.actual, r.reproduction, r.error = map(clean, (r.description, r.expected, r.actual, r.reproduction, r.error))
        r.name = clean(r.name)
        db.add(
            TestResult(
                run_id=run.id,
                product_id=product.id,
                assessment_id=run.assessment_id,
                capability=run.capability,
                name=r.name[:300],
                status=r.status,
                severity=r.severity,
                code=r.code,
                description=r.description,
                expected=r.expected,
                actual=r.actual,
                reproduction=r.reproduction,
                evidence=r.evidence,
                screenshot=r.screenshot,
                error=r.error,
                duration_ms=r.duration_ms,
                tool_version=outcome.tool_version,
            )
        )
    run.status = outcome.status
    run.status_detail = outcome.detail
    run.tool, run.tool_version = outcome.tool, outcome.tool_version
    run.summary, run.metrics, run.artifacts = outcome.summary, outcome.metrics, outcome.artifacts
    run.finished_at = utcnow()
    db.commit()
    audit.record(db, run.owner_id, "testing.run.finished", "test_run", run.id, {"status": run.status, "capability": run.capability})
    _plan_hook(db, run)  # a testing plan, if one is running: record the result and start its next item
    if outcome.status == "cancelled":
        reports.maybe_build_safely(db, product.id, run.owner_id)
        raise JobCancelled()
    autorun_safely(db, product.id, run.owner_id)  # next check in line, if any
