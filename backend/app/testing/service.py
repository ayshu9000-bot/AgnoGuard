"""Creates test runs, executes them on the job queue through adapters, and stores normalised results."""

import logging
import threading
import shutil
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import assessments, audit, product_settings, reports, targets, workflows, workspace
from ..config import settings
from ..db import SessionLocal
from ..digests import file_digest, tree_digest
from ..jobs import JobCancelled, enqueue, handler
from ..models import Job, Product, TestResult, TestRun, utcnow
from ..products import mobile, source_check
from ..sandbox import service as sandbox_service
from ..products.service import capabilities, effective_target, live_target
from ..security import User
from . import needs_input, resources
from .adapters.base import Adapter, AdapterOutcome, RunContext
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
WAITING = "needs-input"  # stopped for a sign-in or code only the owner has; saved, not failed


class RunRequestError(Exception):
    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


def create_run(db: Session, product: Product, capability: str, options: dict[str, Any], approved: bool, user: User) -> TestRun:
    if capability not in ADAPTERS:
        raise RunRequestError("Not available yet.")
    if why := source_check.blocking_reason(product.source_type, product.discovery):  # also products added before this rule
        raise RunRequestError(why)
    cap = next((c for c in capabilities(product) if c["key"] == capability), None)
    if cap is None or cap["status"] not in STARTABLE[capability]:
        raise RunRequestError(cap["reason"] if cap and cap["reason"] else "Not ready.")
    try:
        opts = OPTIONS[capability].model_validate(options)
    except ValidationError as exc:
        raise RunRequestError(exc.errors()[0]["msg"].replace("Value error, ", ""), 422) from exc
    except ValueError as exc:  # cross-field checks (e.g. total request rate)
        raise RunRequestError(str(exc), 422) from exc

    # Source, deployment and mobile UI/deployment checks do not require a running web target URL.
    is_mobile = mobile.is_mobile(product.discovery)
    needs_target = (capability in ("ui", "api", "performance") or (capability == "security" and (bool(getattr(opts, "web", False)) or bool(getattr(opts, "pentest", False))))) and mobile.needs_target(product.discovery, capability)
    target = effective_target(product)
    # A full-stack sandbox: API and load tests go to the backend, not the frontend.
    if capability in ("api", "performance") and not live_target(product):
        target = sandbox_service.backend_url(product) or target
    if needs_target and target is None:
        raise RunRequestError("Needs sandbox or live URL.")
    if not needs_target:
        target = "mobile app" if (is_mobile and capability != "security") else "source code"

    # Production live URL: read-only checks may run (started by hand); writes and load never, even approved.
    # API: state-changing methods. Performance: load above the normal limits.
    needs_approval = bool(opts.needs_approval()) if hasattr(opts, "needs_approval") else bool(getattr(opts, "allow_state_changing", False))
    if needs_target and live_target(product) and product.target_environment == "production":
        if capability == "performance" or needs_approval:
            raise RunRequestError("Write or load tests are not allowed on production targets.")
    if needs_approval and not approved:
        raise RunRequestError(APPROVAL_MESSAGE[capability], 422)
    if _is_intrusive(capability, opts.model_dump(by_alias=True)) and targets.active_engagement(db, product.id, target) is None:
        raise RunRequestError("Audit mode needs a pentest engagement for this target, approved by another admin and open now.", 403)

    busy = db.scalars(select(TestRun.id).where(TestRun.product_id == product.id, TestRun.capability == capability, TestRun.status.in_(ACTIVE))).first()
    if busy:
        raise RunRequestError("A run is already in progress.")
    if db.scalars(select(TestRun.id).where(TestRun.product_id == product.id, TestRun.capability == capability, TestRun.status == WAITING)).first():
        raise RunRequestError("This check is waiting for your input. Answer it, skip it, or cancel it first.")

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


# Runs finish on several threads at once: one at a time decides what to start, so nothing starts twice.
_AUTORUN_LOCK = threading.Lock()


def autorun(db: Session, product: Product, user_id: str) -> TestRun | None:
    """Start every check of the latest assessment that can run now. Returns the first one started."""
    with _AUTORUN_LOCK:
        db.expire_all()
        return _autorun(db, product, user_id)


def _autorun(db: Session, product: Product, user_id: str) -> TestRun | None:
    """Start the next check of the latest assessment once the app can be reached.

    Choosing an assessment type is the request to run its checks, so they start by themselves,
    with default settings only: API read-only, performance at normal load. Anything that needs
    approval (state-changing requests, high load) is never started automatically.
    Every check that is ready starts at once. Each check runs once per
    assessment; "Run again" stays manual.
    """
    if not settings.auto_run_checks:
        return None
    current = assessments.latest(db, product.id)
    if current is None:
        return None
    if reports.is_stopped(db, current.id):  # ended with "Finish now"
        return None
    info = assessments.describe(db, product, current)
    active = set(db.scalars(select(TestRun.capability).where(TestRun.product_id == product.id, TestRun.status.in_(ACTIVE))))
    if "performance" in active:  # a load test runs alone: others would distort it, and be distorted by it
        return None
    first = None
    for step in workflows.plan(db, current):  # the assessment's workflow: order, on/off, conditions
        key = step["capability"]
        check = next((c for c in info["checks"] if c["key"] == key), None)
        if step["next"] != "go" or check is None or check["status"] != "ready" or check["run_id"]:
            continue
        if key == "security" and not settings.auto_security_scan:
            continue
        if check.get("reason") == assessments.PRODUCTION_MANUAL:
            continue  # a production app is only tested when a person starts the check
        if key == "performance" and active:
            continue  # started when the others have finished
        try:
            run = create_run(db, product, key, effective_options(key, step["options"]), False, User(id=user_id, display_name="AgnoGuard"))
        except RunRequestError as exc:
            log.info("Auto-run of %s skipped for %s: %s", key, product.id, exc)
            continue
        audit.record(db, user_id, "testing.run.auto", "test_run", run.id, {"capability": key, "target": run.target_url})
        first = first or run
        active.add(key)
        if key == "performance":
            break
    return first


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


def answer_input(db: Session, run: TestRun, action: str, values: dict[str, Any], save: bool, user: User) -> TestRun:
    """The owner's answer to a run that stopped for input: continue it with what they typed, with the saved
    test login, or without (skip: the wall is recorded and the rest is tested as before). The run goes back
    on the queue and continues where it stopped."""
    if run.status != WAITING or not run.pause:
        raise RunRequestError("This run is not waiting for input.")
    if action not in needs_input.ACTIONS:
        raise RunRequestError("Unknown answer.", 422)
    if not needs_input.has_saved_state(run.id):
        raise RunRequestError("The saved state of this run was deleted. Start the check again.")
    need = run.pause.get("need") or {}
    kind = need.get("kind", "")
    pause = dict(run.pause)
    if action == "provide":
        try:
            clean = needs_input.check_values(kind, values, need.get("fields"))
        except needs_input.InputError as exc:
            raise RunRequestError(str(exc), 422) from exc
        if save and kind == "login":
            product = db.get(Product, run.product_id)
            for name, secret in (("username", False), ("password", True)):
                if name in clean:
                    product_settings.put(db, product, "login", name, clean[name], secret)
        needs_input.store_input(run.id, clean)
    elif action == "use-saved":
        if kind == "login" and product_settings.login_config(db, run.product_id) is None:
            raise RunRequestError("No test login is saved for this product. Provide one instead.", 422)
        needs_input.store_input(run.id, {})
    else:
        pause["skipWalls"] = True
    pause.update(resuming=True, attempts=int(pause.get("attempts") or 0) + 1)
    run.pause = pause
    run.status, run.status_detail = "queued", "Continuing"
    db.commit()
    job = enqueue(db, "testing.run", user.id, run.product_id, {"runId": run.id})
    run.job_id = job.id
    db.commit()
    return run


def cancel_run(db: Session, run: TestRun) -> None:
    if run.status == WAITING:  # nothing is running: end it and drop the saved state
        run.status, run.status_detail, run.finished_at, run.pause = "cancelled", "Cancelled while waiting for input", utcnow(), None
        needs_input.clear(run.id)
        db.commit()
        return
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


def expire_waiting_runs() -> int:
    """A run that waited for the owner longer than AGNOGUARD_PAUSE_KEEP_HOURS ends as blocked (never as
    passed), its saved state is deleted, and the report can settle. Starting the check again begins anew."""
    from datetime import UTC, datetime, timedelta

    limit = datetime.now(UTC) - timedelta(hours=settings.pause_keep_hours)
    ended = 0
    with SessionLocal() as db:
        for run in db.scalars(select(TestRun).where(TestRun.status == WAITING)):
            since = (run.pause or {}).get("pausedAt")
            try:
                waited_since = datetime.fromisoformat(since) if since else None
            except ValueError:
                waited_since = None
            if waited_since is not None and waited_since.tzinfo is None:
                waited_since = waited_since.replace(tzinfo=UTC)
            if waited_since is None or waited_since > limit:
                continue
            run.status, run.status_detail, run.finished_at, run.pause = "blocked", "Waited too long for input", utcnow(), None
            needs_input.clear(run.id)
            db.commit()
            audit.record(db, "system", "testing.run.pause_expired", "test_run", run.id, {"hours": settings.pause_keep_hours})
            reports.maybe_build_safely(db, run.product_id, run.owner_id)
            ended += 1
    return ended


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
    if live_target(product) or not product.sandbox or target_url not in (product.sandbox.url, sandbox_service.backend_url(product)):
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


def backend_target(product_id: str, target_url: str) -> str:
    """The separate backend's URL when `target_url` is a full-stack sandbox's frontend."""
    with SessionLocal() as db:
        product = db.get(Product, product_id)
        if product is None or not product.sandbox or product.sandbox.url != target_url:
            return target_url
        return sandbox_service.backend_url(product) or target_url


def agent_run_context(product_id: str, capability: str, target_url: str) -> dict[str, Any]:
    """What the agent workflow's checks need to run exactly like a run started by hand: the browser joins
    the sandbox's network (a dev server refuses other host names), and the product's test headers and test
    login are used. Without this the browser reached the app as host.docker.internal and was refused (403)."""
    with SessionLocal() as db:
        product = db.get(Product, product_id)
        if product is None:
            return {}
        network, inner = _sandbox_network(product, target_url) if capability == "ui" and target_url else (None, None)
        login = product_settings.login_config(db, product_id) if capability == "ui" else None
        return {
            "sandbox_network": network,
            "sandbox_inner_url": inner,
            "headers": product_settings.values(db, product_id, "test"),
            "secrets": product_settings.secret_values(db, product_id) + ([login["username"]] if login else []),
            "login": login,
        }


def park_for_input(workflow_run_id: str, product_id: str, run_id: str, capability: str, target_url: str, options: dict[str, Any], outcome: Any) -> bool:
    """A check started by the agent workflow stopped for something only the owner has. Give it a real run in
    the waiting state, so the owner can answer on the product page and it continues from where it stopped."""
    from ..models import AgentWorkflowRun

    with SessionLocal() as db:
        product = db.get(Product, product_id)
        wf = db.get(AgentWorkflowRun, workflow_run_id) if workflow_run_id else None
        if product is None:
            return False
        owner = wf.owner_id if wf else getattr(product, "owner_id", "system")
        db.add(
            TestRun(
                id=run_id, product_id=product_id, assessment_id=wf.assessment_id if wf else None, capability=capability,
                status=WAITING, status_detail=(outcome.detail or "Waiting for input")[:500], target_url=target_url, options=options,
                tool=outcome.tool, tool_version=outcome.tool_version, artifacts=outcome.artifacts, owner_id=owner, started_at=utcnow(),
                pause={"need": outcome.pause, "attempts": 0, "resuming": False, "pausedAt": utcnow().isoformat()},
            )
        )  # fmt: skip
        db.commit()
        audit.record(db, owner, "testing.run.paused", "test_run", run_id, {"capability": capability, "kind": (outcome.pause or {}).get("kind"), "page": (outcome.pause or {}).get("path"), "attempts": 0})
    return True


def _plan_hook(db: Session, run: TestRun) -> None:
    from .. import planner  # late import: the planner starts runs through this module

    planner.on_run_finished_safely(db, run)
    from ..orchestration import resume as _orchestrator  # late import: avoid cycles

    _orchestrator.on_test_run_finished_safely(db, run)


def _current_source_digest(product: Product) -> str | None:
    """Read from disk, so a change after analysis shows up as a different source."""
    if not product.source_root:
        return None
    ws = workspace.product_dir(product.id)
    package = ws / f"artifact.{product.source_type}"
    return file_digest(package) if package.is_file() else tree_digest(ws / product.source_root)


def _is_intrusive(capability: str, options: dict[str, Any]) -> bool:
    return capability == "security" and bool(options.get("pentest")) and options.get("pentestMode") == "audit"


def _engagement_over(product_id: str, target_url: str) -> bool:
    with SessionLocal() as db:
        return targets.active_engagement(db, product_id, target_url) is None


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
    sandbox_service.touch(db, run.product_id)  # using the app: its stop-timer starts again

    # Record what is about to be tested; the release gate refuses results for anything else.
    run.source_digest = _current_source_digest(product)
    built = product.sandbox if product.sandbox and product.sandbox.status == "running" and not live_target(product) else None
    run.artifact_digest = run.source_digest if mobile.is_mobile(product.discovery) else (built.image_digest if built else None)
    db.commit()

    adapter = ADAPTERS[run.capability]
    work = Path(tempfile.mkdtemp(prefix=f"agnoguard-{run.id}-"))
    try:
        root = workspace.product_dir(product.id) / product.source_root if product.source_root else None
        wants_network = run.capability == "ui" or (run.capability == "security" and bool(run.options.get("web")))
        network, inner_url = _sandbox_network(product, run.target_url) if wants_network else (None, None)
        # The test login signs in and so sends data: never to a production target unless the run was approved.
        login = product_settings.login_config(db, product.id) if run.capability == "ui" else None
        login_note = None
        if login and live_target(product) and product.target_environment == "production" and not run.approved_by:
            login, login_note = None, "A test login is set, but signing in to a production target needs an approved run."
        # Continuing after the owner answered: what they typed is used for this run only (kept encrypted until now).
        pause = dict(run.pause or {})
        resuming = bool(pause.get("resuming")) and needs_input.has_saved_state(run.id)
        given = needs_input.take_input(run.id) if resuming else {}
        if given.get("username") and given.get("password") and run.capability == "ui" and (pause.get("need") or {}).get("kind") != "app-screen":
            login = {**(login or {}), "username": given["username"], "password": given["password"]}
            login_note = None
        skip_walls = bool(pause.get("skipWalls")) or int(pause.get("attempts") or 0) >= settings.max_input_attempts
        intrusive, product_id, target_url = _is_intrusive(run.capability, run.options), product.id, run.target_url
        if intrusive and _engagement_over(product_id, target_url):
            raise RunRequestError("The pentest engagement is no longer active.")
        ctx = RunContext(
            run_id=run.id,
            target_url=run.target_url,
            options=run.options,
            work_dir=work,
            product_root=root,
            discovery=product.discovery or {},
            # An intrusive run also stops the moment its engagement is killed or its window closes.
            should_cancel=lambda: _cancel_requested(job.id) or (intrusive and _engagement_over(product_id, target_url)),
            headers=product_settings.values(db, product.id, "test"),
            secrets=product_settings.secret_values(db, product.id) + ([login["username"]] if login else []) + [v for v in given.values() if len(v) >= 4],
            resuming=resuming,
            # A mobile screen's own fields are all typed into the app; the web crawler only takes a code here.
            input_values=given if (pause.get("need") or {}).get("kind") == "app-screen" else {k: v for k, v in given.items() if k == "code"},
            skip_walls=skip_walls,
            login=login,
            login_note=login_note,
            product_id=product.id,
            source_type=product.source_type or "",
            target_kind="live" if live_target(product) else "sandbox",
            sandbox_network=network,
            sandbox_inner_url=inner_url,
            progress=lambda detail: _progress(run.id, detail),
        )
        try:
            with resources.run_slot(run.capability, ctx.progress, ctx.should_cancel):
                outcome = adapter.run(ctx)
        except resources.NotEnoughMemory as exc:  # never a pass: the check did not run
            outcome = AdapterOutcome(status="blocked", tool=adapter.tool, tool_version=adapter.version(), detail=str(exc)[:480])
    except Exception:
        log.exception("Adapter crashed for run %s", run.id)
        run.status, run.status_detail, run.error, run.finished_at = "error", "Tool error", "The testing tool failed unexpectedly.", utcnow()
        db.commit()
        _plan_hook(db, run)
        reports.maybe_build_safely(db, product.id, run.owner_id)
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)

    if outcome.status == WAITING:  # the app asked for something only the owner has: save, wait, let other checks go on
        run.status, run.status_detail = WAITING, (outcome.detail or "Waiting for input")[:500]
        run.pause = {**pause, "need": outcome.pause, "resuming": False, "pausedAt": utcnow().isoformat()}
        run.tool, run.tool_version, run.artifacts = outcome.tool, outcome.tool_version, outcome.artifacts
        db.commit()
        audit.record(db, run.owner_id, "testing.run.paused", "test_run", run.id, {"capability": run.capability, "kind": (outcome.pause or {}).get("kind"), "page": (outcome.pause or {}).get("path"), "attempts": pause.get("attempts") or 0})
        autorun_safely(db, product.id, run.owner_id)  # the other checks do not wait for this one
        return
    if run.pause:  # it was waiting and has now finished: the report says it was continued
        outcome.summary = {**(outcome.summary or {}), "continuedAfterInput": int(pause.get("attempts") or 0)}
        run.pause = None
        needs_input.clear(run.id)
    hidden = product_settings.secret_values(db, product.id) + list(product_settings.values(db, product.id, "test").values()) + [v for v in given.values() if len(v) >= 4]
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
    sandbox_service.touch(db, run.product_id)
    audit.record(db, run.owner_id, "testing.run.finished", "test_run", run.id, {"status": run.status, "capability": run.capability})
    _plan_hook(db, run)  # a testing plan, if one is running: record the result and start its next item
    if outcome.status == "cancelled":
        reports.maybe_build_safely(db, product.id, run.owner_id)
        raise JobCancelled()
    autorun_safely(db, product.id, run.owner_id)  # next check in line, if any
