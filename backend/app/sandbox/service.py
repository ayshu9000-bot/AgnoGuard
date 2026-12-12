"""Sandbox lifecycle: build the image, start the container, wait for it to answer, stop it.

The product's code runs only inside the container (see docker.run_args for the limits).
A sandbox stops by itself after `sandbox_ttl_minutes`.
"""

import hashlib
import json
import logging
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import assessments, audit, product_settings, workspace
from ..config import settings
from ..db import SessionLocal
from ..digests import image_digest
from ..jobs import JobCancelled, enqueue, handler
from ..products import mobile
from ..models import Job, Product, Sandbox, utcnow
from ..testing.adapters.base import run_process
from ..testing.redact import redact
from . import build_progress, docker
from .. import run_check
from .recipe import DOCKERIGNORE, LEGACY_SIGNATURES, Unsupported, plan
from .services import LABELS as SERVICE_LABELS

log = logging.getLogger("agnoguard.sandbox")

RUNTIME_CHECKS = {"ui", "api", "performance", "deployment"}
NO_WEB_SERVER = {"library", "desktop", "mobile-app", "mobile-artifact"}
ACTIVE = ("building", "starting")


def build_state(product: Product) -> str:
    """not-needed | waiting | building | built | failed: where the app's build stands.

    Nothing is built when the owner tests a live URL, or when the upload is already built
    (an .apk) or has nothing that runs. A stopped sandbox has to be built and started again.
    """
    if product.target_url and product.target_authorized_at:
        return "not-needed"
    if not needs_web_server(product.discovery):
        return "not-needed"
    status = product.sandbox.status if product.sandbox else None
    if status in ACTIVE:
        return "building"
    if status == "running":
        return "built"
    return "failed" if status == "failed" else "waiting"


def build_blocker(product: Product) -> str | None:
    """Why testing can't start yet because the app isn't built, or None (built, or nothing to build)."""
    state = build_state(product)
    if state in ("built", "not-needed"):
        return None
    if state == "building":
        return "Building the app…"
    if state == "failed":
        return "The build failed: fix it, then build again"
    if ((product.discovery or {}).get("preflight") or {}).get("confirmed") is False:
        return "Confirm the pre-flight report to build the app"
    return "Build the app first"


def needs_web_server(discovery: dict | None) -> bool:
    """Whether the sandbox should run this product's web part.

    A hybrid app (Capacitor / Ionic) is a web app packed as a mobile app: its web part runs like any
    web app, and its Android part is tested on the emulator.
    """
    d = discovery or {}
    return mobile.web_part(d) or d.get("applicationType") not in NO_WEB_SERVER


class SandboxError(Exception):
    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


def image_name(product_id: str) -> str:
    return f"agnoguard/{product_id.lower()}:latest"


def container_name(product_id: str) -> str:
    return f"agnoguard-{product_id.lower()}"


def _dir(product_id: str):
    d = settings.sandbox_dir / product_id
    d.mkdir(parents=True, exist_ok=True)
    return d


ACTIVITY_LOG = "activity.log"


def _note(product_id: str, text: str, *, reset: bool = False) -> None:
    """One line in the build's activity trail: what the backend is doing, with the time.
    Never raises: the trail is for the owner to read, the build doesn't depend on it."""
    try:
        path = _dir(product_id) / ACTIVITY_LOG
        line = f"{datetime.now(UTC).isoformat(timespec='seconds')}\t{text.replace(chr(10), ' ')[:300]}\n"
        with path.open("w" if reset else "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        log.warning("Could not write the activity trail for %s", product_id)


def _build_progress(product: Product, steps: list[dict[str, str]]) -> dict | None:
    """Where the build stands: current step in words, time used against the limit, and how long it has been quiet."""
    sb = product.sandbox
    log_file = settings.sandbox_dir / product.id / "build.log"
    if not steps or not log_file.exists():
        return None
    active = bool(sb and sb.status in ACTIVE)
    now = datetime.now(UTC)
    started = datetime.fromisoformat(steps[0]["at"])
    ended = now if active else datetime.fromisoformat(steps[-1]["at"])
    quiet = max(0, int(now.timestamp() - log_file.stat().st_mtime)) if active else None
    text = log_file.read_text(encoding="utf-8", errors="replace")[-200_000:]
    return {
        "elapsedSeconds": max(0, int((ended - started).total_seconds())),
        "limitSeconds": settings.sandbox_build_timeout_s,
        "quietSeconds": quiet,
        "step": build_progress.current_step(text),
    }


def activity(product: Product, full: bool = False) -> dict:
    """What the build is doing right now: status, the step trail, and the live log (secrets redacted).

    The log has download ticks and package warnings folded into counts unless `full` is asked for."""
    steps: list[dict[str, str]] = []
    path = settings.sandbox_dir / product.id / ACTIVITY_LOG
    if path.exists():
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]:
            at, _, text = raw.partition("\t")
            if text and (not steps or steps[-1]["text"] != text):
                steps.append({"at": at, "text": product_secrets_redacted(product.id, text)})
    sb = product.sandbox
    log_text, hidden = (logs(product), {}) if full else build_progress.tidy(logs(product))
    return {
        "status": sb.status if sb else "none",
        "detail": sb.detail if sb else None,
        "recipe": sb.recipe if sb else None,
        "steps": steps,
        "log": log_text,
        "hidden": hidden,
        "progress": _build_progress(product, steps),
    }


# ── Start / stop ─────────────────────────────────────────────────────────────
def start(db: Session, product: Product, user_id: str) -> Sandbox:
    if product.status != "ready" or not product.source_root:
        raise SandboxError("Source not ready.")
    ok, detail = docker.status()
    if not ok:
        raise SandboxError(detail)
    sb = product.sandbox
    if sb and sb.status in ACTIVE:
        raise SandboxError("Already building.")
    if sb and sb.status == "running":
        if docker.is_running(container_name(product.id)):
            return sb
        _teardown(sb)
    if sb is None:
        sb = Sandbox(product_id=product.id)
        db.add(sb)
    sb.status, sb.detail, sb.url, sb.container, sb.started_at, sb.expires_at = "building", "Queued", None, None, None, None
    sb.image_digest = None  # a rebuild is a different artifact until proven otherwise
    db.commit()
    _note(product.id, "Queued", reset=True)
    job = enqueue(db, "sandbox.up", user_id, product.id)
    sb.job_id = job.id
    db.commit()
    return sb


def stop(db: Session, product: Product, detail: str = "Stopped") -> None:
    sb = product.sandbox
    if sb is None:
        return
    if sb.job_id and sb.status in ACTIVE:
        job = db.get(Job, sb.job_id)
        if job and job.status in ("queued", "running"):
            job.cancel_requested = True
            if job.status == "queued":
                job.status, job.finished_at = "cancelled", utcnow()
    _teardown(sb)
    sb.status, sb.detail, sb.url, sb.container, sb.expires_at = "stopped", detail, None, None, None
    db.commit()


def destroy(product_id: str) -> None:
    """Remove container, image and build files (product deletion)."""
    try:
        docker.remove(companion_name(product_id), companion_image_name(product_id))
        docker.remove(container_name(product_id), image_name(product_id))
        docker.remove_all(product_id)
    except (docker.DockerError, OSError, subprocess.TimeoutExpired):
        pass
    shutil.rmtree(settings.sandbox_dir / product_id, ignore_errors=True)


def _teardown(sb: Sandbox) -> None:
    """Remove the app and its databases (and their data). The image is kept so a restart is fast."""
    try:
        docker.remove(container_name(sb.product_id))
        docker.remove_all(sb.product_id)
    except (docker.DockerError, OSError, subprocess.TimeoutExpired):
        log.warning("Could not remove sandbox containers for %s", sb.product_id)


def service_name(product_id: str, kind: str) -> str:
    return f"agnoguard-{product_id.lower()}-{kind}"


def relay_name(product_id: str) -> str:
    return f"agnoguard-{product_id.lower()}-relay"


def _start_relay(product_id: str, ports: list[int], network: str) -> str | None:
    """No-internet sandboxes: open the app's ports on 127.0.0.1 through the relay. Returns the
    relay's name, or None if it couldn't start."""
    name = relay_name(product_id)
    docker.remove(name)
    if docker.run(docker.relay_args(name, product_id, ports), timeout=120).returncode != 0:
        return None
    if docker.run(["network", "connect", network, name], timeout=60).returncode != 0:
        docker.remove(name)
        return None
    return name


def _start_services(product_id: str, recipe, work: Path, job_id: str, network: str | None = None) -> tuple[str | None, str | None]:
    """Start the databases. Returns (container whose network the app joins, error message)."""
    if not recipe.services:
        return None, None
    try:
        return _start_services_unchecked(product_id, recipe, work, job_id, network)
    except (docker.DockerError, OSError, subprocess.TimeoutExpired):
        log.warning("Starting databases failed for %s", product_id, exc_info=True)
        return None, "Docker didn't answer in time while starting the database"


def _start_services_unchecked(product_id: str, recipe, work: Path, job_id: str, network: str | None = None) -> tuple[str | None, str | None]:
    volume = f"agnoguard-{product_id.lower()}-sock"
    docker.create_volume(volume, product_id)
    holder = None
    for svc in recipe.services:
        name = service_name(product_id, svc.kind)
        volumes = {volume: svc.socket_dir} if svc.socket_dir else {}
        # The first database holds the shared network (and publishes the app's ports when the sandbox may use the internet).
        out = docker.run(docker.service_args(svc.image, name, product_id, recipe.ports, svc.env, volumes, holder, network if holder is None else None))
        if out.returncode != 0:
            return holder, f"{SERVICE_LABELS[svc.kind]} couldn't be created"
        for i, dump in enumerate(svc.dumps):  # loaded by the database on its first start
            docker.run(["cp", str(dump), f"{name}:/docker-entrypoint-initdb.d/{i:02d}-{dump.name}"], timeout=120)
        if docker.run(["start", name], timeout=120).returncode != 0:
            return holder, f"{SERVICE_LABELS[svc.kind]} didn't start"
        holder = holder or name
    for svc in recipe.services:
        if not _wait_service(service_name(product_id, svc.kind), svc.health, job_id):
            try:
                (work / "app.log").write_text(f"── {svc.kind} ──\n" + docker.logs(service_name(product_id, svc.kind)), encoding="utf-8")
            except (docker.DockerError, OSError, subprocess.TimeoutExpired):
                pass
            return holder, f"{SERVICE_LABELS[svc.kind]} didn't become ready · see logs"
    return holder, None


def _wait_service(name: str, health: list[str], job_id: str, timeout_s: float | None = None) -> bool:
    deadline = time.monotonic() + (timeout_s or settings.sandbox_db_ready_timeout_s)
    while time.monotonic() < deadline:
        if _cancelled(job_id):
            return False
        try:
            if docker.run(["exec", name, *health], timeout=30).returncode == 0:
                return True
        except subprocess.TimeoutExpired:
            pass  # a busy database; try again until the deadline
        time.sleep(2)
    return False


def _assessment_needs_sandbox(db: Session, product: Product) -> bool:
    """Return True only when the latest assessment includes a runtime web check (ui/api/performance)."""
    latest = assessments.latest(db, product.id)
    if latest is None:
        return True
    checks = set(latest.checks or [])
    if not (checks & {"ui", "api", "performance"}):
        return False
    return any(mobile.needs_target(product.discovery, c) for c in (checks & {"ui", "api", "performance"}))


def maybe_autostart(db: Session, product: Product, user_id: str) -> None:
    """Start the sandbox when the latest assessment needs a running app and no live URL is set."""
    if not settings.sandbox_autostart or product.status != "ready" or product.target_url:
        return
    if not needs_web_server(product.discovery):
        return  # nothing to run; app checks are skipped for these
    if not _assessment_needs_sandbox(db, product):
        return  # security-only and deployment-only assessments do not need a running app
    if product.sandbox and product.sandbox.status in (*ACTIVE, "running"):
        return
    if not docker.status()[0]:
        return
    try:
        start(db, product, user_id)
    except (SandboxError, Unsupported):
        pass


def companion_name(product_id: str) -> str:
    return f"agnoguard-{product_id.lower()}-companion"


def companion_image_name(product_id: str) -> str:
    return f"agnoguard/{product_id.lower()}-companion:latest"


COMPANION_FILE = "companion.json"


def companion_info(product_id: str) -> dict | None:
    """The separate backend of a full-stack sandbox ({"dir", "url"}), or None for a single app."""
    try:
        return json.loads((settings.sandbox_dir / product_id / COMPANION_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def backend_url(product: Product) -> str | None:
    """Where the separate backend answers, while the sandbox is running."""
    sb = product.sandbox
    info = companion_info(product.id)
    return info.get("url") if info and sb and sb.status == "running" else None


def logs(product: Product, stream: str = "all") -> str:
    """Build log + recent container output, secrets redacted. A full-stack sandbox keeps the
    frontend's and the backend's apart; `stream` picks one."""
    work = settings.sandbox_dir / product.id
    sb = product.sandbox
    split = companion_info(product.id) is not None
    live = bool(sb and sb.status in ("starting", "running"))
    parts: list[str] = []

    def add(label: str, build_log: Path, container: str | None, saved_log: Path) -> None:
        if build_log.exists():
            parts.append(f"── {label}Build ──\n" + build_log.read_text(encoding="utf-8", errors="replace")[-30_000:])
        if live and container:
            try:
                parts.append(f"── {label}App ──\n" + docker.logs(container))
            except (docker.DockerError, OSError, subprocess.TimeoutExpired):
                pass
        elif saved_log.exists():
            parts.append(f"── {label}App ──\n" + saved_log.read_text(encoding="utf-8", errors="replace"))

    if not split or stream in ("all", "frontend"):
        add("Frontend " if split else "", work / "build.log", sb.container if sb else None, work / "app.log")
    if split and stream in ("all", "backend"):
        add("Backend ", work / "build-companion.log", companion_name(product.id), work / "app-companion.log")
    return product_secrets_redacted(product.id, redact("\n\n".join(parts), limit=60_000) or "")


def product_secrets_redacted(product_id: str, text: str) -> str:
    """Remove the product's own secret values (an app may print its settings)."""
    with SessionLocal() as s:
        return product_settings.redact_known(text, product_settings.secret_values(s, product_id))


# ── The job ──────────────────────────────────────────────────────────────────
def _set(db: Session, sb: Sandbox, status: str, detail: str | None) -> None:
    sb.status, sb.detail = status, detail
    db.commit()
    _note(sb.product_id, detail or status.capitalize())
    if status == "failed":
        audit.record(db, "system", "sandbox.failed", "product", sb.product_id, {"reason": detail})
        _explain(db, sb)


def _explain(db: Session, sb: Sandbox) -> None:
    """Ask the AI model to explain the failure to the owner (advisory; needs a key in .env)."""
    from .. import explain  # late import: explain depends on the testing package

    try:
        product = db.get(Product, sb.product_id)
        if product is not None:
            explain.request(db, product, product.owner_id)
    except Exception:
        log.exception("Couldn't queue a failure explanation for %s", sb.product_id)


def _cancelled(job_id: str) -> bool:
    """Stop when cancel was asked for, or when the job is gone (its product was deleted)."""
    with SessionLocal() as s:
        job = s.get(Job, job_id)
        return job is None or job.cancel_requested


def _needs_legacy(build_log: Path) -> bool:
    text = build_log.read_text(encoding="utf-8", errors="replace")[-200_000:] if build_log.exists() else ""
    return any(sig in text for sig in LEGACY_SIGNATURES)


def _still_wanted(product_id: str) -> bool:
    with SessionLocal() as s:
        sb = s.get(Sandbox, product_id)
        return sb is not None and sb.status in ACTIVE


def _abandon(product_id: str) -> None:
    """The sandbox was stopped or its product deleted mid-way: clean up and end the job."""
    try:
        docker.remove(container_name(product_id))
    except (docker.DockerError, OSError, subprocess.TimeoutExpired):
        pass
    raise JobCancelled()


def _pull_services(db: Session, sb: Sandbox, recipe, work: Path) -> str | None:
    """Download database images first, with the build time limit and a status the owner can see
    (`docker create` would pull silently and hit the short command timeout)."""
    for svc in recipe.services:
        label = SERVICE_LABELS[svc.kind]
        try:
            if docker.run(["image", "inspect", svc.image], timeout=30).returncode == 0:
                continue
            _set(db, sb, "starting", f"Downloading {label}")
            out = docker.run(["pull", svc.image], timeout=settings.sandbox_build_timeout_s)
        except subprocess.TimeoutExpired:
            return f"Downloading {label} took too long"
        except (docker.DockerError, OSError) as exc:
            return f"Docker error: {exc}"[:500]
        if out.returncode != 0:
            (work / "app.log").write_text(f"── docker pull {svc.image} ──\n{out.stderr}", encoding="utf-8")
            return f"{label} couldn't be downloaded · see logs"
    return None


@handler("sandbox.up")
def bring_up(db: Session, job: Job) -> None:
    try:
        _bring_up(db, job)
    except JobCancelled:
        raise
    except Exception:
        # Never leave the sandbox stuck on "Building"/"Starting": mark it failed, clean up, and let
        # the job runner record the error.
        db.rollback()
        sb = db.get(Sandbox, job.product_id)
        if sb is not None and sb.status in ACTIVE:
            try:
                docker.remove_all(job.product_id)
            except (docker.DockerError, OSError, subprocess.TimeoutExpired):
                pass
            _set(db, sb, "failed", "Something went wrong while starting · try again")
        raise
    finally:
        _report_if_failed(db, job)


def _report_if_failed(db: Session, job: Job) -> None:
    """A failed build ends the checks that need the app: the assessment may now have settled."""
    try:
        sb = db.get(Sandbox, job.product_id)
        if sb is not None and sb.status == "failed":
            from ..reports import maybe_build_safely  # late import: reports read assessment state

            maybe_build_safely(db, job.product_id, job.owner_id)
    except Exception:
        log.exception("Couldn't check for a report after the sandbox failed")


def _bring_up(db: Session, job: Job) -> None:
    product = db.get(Product, job.product_id)
    sb = product.sandbox if product else None
    if product is None or sb is None or sb.status not in ACTIVE:
        return
    try:  # a required runtime that is missing must fail now, not after a long build
        docker.runtime_flags()
    except docker.DockerError as exc:
        _set(db, sb, "failed", str(exc))
        return
    checks = run_check.build_checks()
    if run_check.blockers(checks):
        _set(db, sb, "failed", f"Not started. {run_check.explain(checks)}"[:500])
        return
    work = _dir(product.id)
    root = workspace.product_dir(product.id) / (product.source_root or "")

    image, name = image_name(product.id), container_name(product.id)
    recipe = None
    for stale in (COMPANION_FILE, "app.log", "build-companion.log", "app-companion.log"):
        (work / stale).unlink(missing_ok=True)
    built_from = ""
    # A failed Python build that shows an old-package error gets one more try in compatibility mode.
    for legacy in (False, True):
        try:
            recipe = plan(root, product.discovery or {}, legacy=legacy)
        except Unsupported as exc:
            _set(db, sb, "failed", str(exc))
            return
        sb.recipe = recipe.kind
        if recipe.companion is not None:
            (work / COMPANION_FILE).write_text(json.dumps({"dir": recipe.companion.subdir, "url": None}), encoding="utf-8")
        _note(product.id, f"Recipe: {recipe.kind}" + (f" · databases: {', '.join(SERVICE_LABELS[s.kind] for s in recipe.services)}" if recipe.services else ""))
        context = root / recipe.subdir if recipe.subdir else root  # the app's own folder
        if recipe.dockerfile is not None:
            dockerfile = work / "Dockerfile"
            dockerfile.write_text(recipe.dockerfile, encoding="utf-8")
            (work / "Dockerfile.dockerignore").write_text(DOCKERIGNORE + "".join(f"{p}\n" for p in recipe.ignore), encoding="utf-8")
        else:
            dockerfile = context / "Dockerfile"

        built_from = built_from or _fingerprint(context, dockerfile)
        if _already_built(image, work / "built.txt", built_from):
            docker.remove(name)  # a stale container from an earlier run
            _note(product.id, "Nothing changed since the last build: using it again")
            break
        _set(db, sb, "building", "Building in compatibility mode" if legacy else "Building")
        try:
            docker.remove(name)  # a stale container from an earlier run
            result = run_process(
                [docker.cli() or "docker", *docker.build_args(context, dockerfile, image, product.id)],
                cwd=work,
                log_path=work / "build.log",
                timeout_s=settings.sandbox_build_timeout_s,
                should_cancel=lambda: _cancelled(job.id),
                env=docker.env({"DOCKER_BUILDKIT": "1"}),
            )
        except (docker.DockerError, OSError) as exc:
            _set(db, sb, "failed", f"Docker error: {exc}"[:500])
            return
        if result.cancelled or not _still_wanted(product.id):
            _abandon(product.id)
        if result.timed_out:
            _set(db, sb, "failed", "Build took too long")
            return
        if result.exit_code == 0:
            (work / "built.txt").write_text(built_from, encoding="utf-8")
            _note(product.id, "Image built")
            break
        if legacy or recipe.kind != "python" or not _needs_legacy(work / "build.log"):
            _set(db, sb, "failed", "Build failed · see logs" + (" (also in compatibility mode)" if legacy else ""))
            return
        # Keep the first attempt's log for the owner; the retry writes a fresh one.
        (work / "build.log").replace(work / "build-first-try.log")
    assert recipe is not None
    if recipe.companion is not None and not _build_companion(db, sb, job, recipe.companion, root, work):
        return

    if not _still_wanted(product.id):
        _abandon(product.id)
    docker.remove_all(product.id)  # databases left from an earlier run start fresh
    try:  # no internet while it runs (the build above could download packages)
        network = None if settings.sandbox_internet else docker.create_network(product.id)
    except (docker.DockerError, subprocess.TimeoutExpired):
        _set(db, sb, "failed", "Couldn't create the sandbox network")
        return
    if recipe.services:
        if error := _pull_services(db, sb, recipe, work):
            _set(db, sb, "failed", error)
            return
        if not _still_wanted(product.id):
            _abandon(product.id)
        _set(db, sb, "starting", "Starting " + ", ".join(SERVICE_LABELS[s.kind] for s in recipe.services))
    ports = [*recipe.ports, *([recipe.companion.ports[0]] if recipe.companion else [])]
    holder, error = _start_services(product.id, replace(recipe, ports=ports), work, job.id, network)
    if not _still_wanted(product.id):
        _abandon(product.id)
    if error:
        docker.remove_all(product.id)
        _set(db, sb, "failed", error)
        return

    comp = recipe.companion
    publish = [*recipe.ports, *([comp.ports[0]] if comp else [])]
    comp_env: dict[str, str] = {}
    if comp is not None:  # the frontend reaches the backend on localhost (one shared network namespace)
        url = f"http://localhost:{comp.ports[0]}"
        comp_env = dict.fromkeys(("BACKEND_URL", "API_URL", "VITE_API_URL", "REACT_APP_API_URL", "NEXT_PUBLIC_API_URL"), url)

    _set(db, sb, "starting", "Starting")
    # Database connection details first, the owner's own settings override them.
    user_env = {**comp_env, **recipe.service_env, **product_settings.values(db, product.id, "app")}
    env_file = docker.write_env_file(work / "app.env", user_env) if user_env else None
    volumes = {f"agnoguard-{product.id.lower()}-sock": s.socket_dir for s in recipe.services if s.socket_dir}
    try:
        out = docker.run(docker.run_args(image, name, product.id, publish, recipe.env, env_file, network_of=holder, volumes=volumes, network=network))
    finally:
        if env_file:
            docker.remove_secret_file(env_file)  # the container has its copy; don't keep secrets on disk (a brief lock is retried)
    if out.returncode != 0:
        (work / "app.log").write_text(out.stderr, encoding="utf-8")
        docker.remove_all(product.id)
        _set(db, sb, "failed", "Container didn't start · see logs")
        return
    sb.container = name
    db.commit()

    relay = None
    if network:
        relay = _start_relay(product.id, publish, network)
        if relay is None:
            docker.remove(name)
            docker.remove_all(product.id)
            sb.container = None
            _set(db, sb, "failed", "Couldn't open the app's port")
            return

    if comp is not None and (error := _start_companion(db, product, comp, recipe, work, holder or name)):
        _save_logs(work, name, product.id)
        docker.remove(name)
        docker.remove_all(product.id)
        sb.container = None
        _set(db, sb, "failed", error)
        return

    _note(product.id, "Waiting for the app to answer")
    url = _wait_healthy(name, recipe.ports, job.id, ports_of=relay or holder)
    if not _still_wanted(product.id):
        _abandon(product.id)
    if url is None:
        _save_logs(work, name, product.id)
        docker.remove(name)
        docker.remove_all(product.id)
        sb.container = None
        _set(db, sb, "failed", "App didn't respond · see logs")
        return

    if comp is not None:
        _note(product.id, "Waiting for the backend to answer")
        api_url = _wait_healthy(companion_name(product.id), [comp.ports[0]], job.id, ports_of=relay or holder or name)
        if not _still_wanted(product.id):
            _abandon(product.id)
        if api_url is None:
            _save_logs(work, name, product.id)
            docker.remove(name)
            docker.remove_all(product.id)
            sb.container = None
            _set(db, sb, "failed", "Backend didn't respond · see logs")
            return
        (work / COMPANION_FILE).write_text(json.dumps({"dir": comp.subdir, "url": api_url}), encoding="utf-8")

    now = utcnow()
    sb.image_digest = image_digest(image, *([companion_image_name(product.id)] if comp else []))
    sb.url, sb.started_at, sb.expires_at = url, now, now + timedelta(minutes=settings.sandbox_ttl_minutes)
    _set(db, sb, "running", recipe.note)
    audit.record(db, job.owner_id, "sandbox.running", "product", product.id, {"recipe": recipe.kind, "url": url})
    from ..products.service import start_checks_after_build  # late import: products depend on the sandbox
    from ..testing.service import autorun_safely  # late import: testing depends on sandbox state

    # The checks that waited for this build start now; a later manual start only runs the automatic checks.
    try:
        started = start_checks_after_build(db, product, job.owner_id)
    except Exception:
        log.exception("Starting the checks after the build failed for %s", product.id)
        started = False
    if not started:
        autorun_safely(db, product.id, job.owner_id)


def _fingerprint(context: Path, dockerfile: Path) -> str:
    """What an image is built from: the Dockerfile and each source file's path, size and change time."""
    digest = hashlib.sha256(dockerfile.read_bytes())
    for folder, dirs, files in os.walk(context):
        dirs[:] = sorted(d for d in dirs if d not in DOCKERIGNORE.split())
        for name in sorted(files):
            path = Path(folder) / name
            info = path.lstat()
            digest.update(f"{path.relative_to(context).as_posix()}\0{info.st_size}\0{info.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def _already_built(image: str, record: Path, fingerprint: str) -> bool:
    """The image from last time still exists and nothing it was built from has changed."""
    try:
        if record.read_text(encoding="utf-8") != fingerprint:
            return False
        return docker.run(["image", "inspect", image], timeout=30).returncode == 0
    except (OSError, docker.DockerError, subprocess.TimeoutExpired):
        return False


def _build_companion(db: Session, sb: Sandbox, job: Job, comp, root: Path, work: Path) -> bool:
    """Build the backend of a full-stack app. False: the sandbox was marked failed."""
    product_id = sb.product_id
    context = root / comp.subdir if comp.subdir else root
    if comp.dockerfile is not None:
        dockerfile = work / "Dockerfile.companion"
        dockerfile.write_text(comp.dockerfile, encoding="utf-8")
        (work / "Dockerfile.companion.dockerignore").write_text(DOCKERIGNORE, encoding="utf-8")  # keeps .env out of the image
    else:
        dockerfile = context / "Dockerfile"
    image, record = companion_image_name(product_id), work / "built-companion.txt"
    built_from = _fingerprint(context, dockerfile)
    if _already_built(image, record, built_from):
        _note(product_id, "Backend unchanged: using the last build")
        return True
    _set(db, sb, "building", "Building the backend")
    try:
        result = run_process(
            [docker.cli() or "docker", *docker.build_args(context, dockerfile, companion_image_name(product_id), product_id)],
            cwd=work,
            log_path=work / "build-companion.log",
            timeout_s=settings.sandbox_build_timeout_s,
            should_cancel=lambda: _cancelled(job.id),
            env=docker.env({"DOCKER_BUILDKIT": "1"}),
        )
    except (docker.DockerError, OSError) as exc:
        _set(db, sb, "failed", f"Docker error: {exc}"[:500])
        return False
    if result.cancelled or not _still_wanted(product_id):
        _abandon(product_id)
    if result.timed_out or result.exit_code != 0:
        _set(db, sb, "failed", "Backend build took too long" if result.timed_out else "Backend build failed · see logs")
        return False
    record.write_text(built_from, encoding="utf-8")
    _note(product_id, "Backend image built")
    return True


def _start_companion(db: Session, product: Product, comp, recipe, work: Path, network_of: str) -> str | None:
    """Start the backend in the app's network namespace. Returns an error message, or None."""
    user_env = {**recipe.service_env, **product_settings.values(db, product.id, "app")}
    env_file = docker.write_env_file(work / "companion.env", user_env) if user_env else None
    volumes = {f"agnoguard-{product.id.lower()}-sock": s.socket_dir for s in recipe.services if s.socket_dir}
    try:
        out = docker.run(
            docker.run_args(
                companion_image_name(product.id), companion_name(product.id), product.id, comp.ports, comp.env, env_file,
                network_of=network_of, volumes=volumes,
            )
        )
    except (docker.DockerError, OSError, subprocess.TimeoutExpired) as exc:
        return f"Backend didn't start: {exc}"[:500]
    finally:
        if env_file:
            docker.remove_secret_file(env_file)
    if out.returncode != 0:
        (work / "app-companion.log").write_text(out.stderr, encoding="utf-8")
        return "Backend didn't start · see logs"
    _note(product.id, "Backend started")
    return None


def _save_logs(work: Path, name: str, product_id: str) -> None:
    """Keep each container's output before it is removed."""
    targets = [(name, "app.log")]
    if companion_info(product_id) is not None:
        targets.append((companion_name(product_id), "app-companion.log"))
    for container, filename in targets:
        try:
            if text := docker.logs(container):
                (work / filename).write_text(text, encoding="utf-8")
        except (docker.DockerError, OSError, subprocess.TimeoutExpired):
            pass


def _wait_healthy(container: str, ports: list[int], job_id: str, ports_of: str | None = None) -> str | None:
    """Any HTTP response on a published port counts as up (an app may answer 404 at /).
    With databases, the ports are published by the container holding the shared network."""
    deadline = time.monotonic() + settings.sandbox_health_timeout_s
    mapping: dict[int, int] = {}
    while time.monotonic() < deadline:
        if _cancelled(job_id) or not docker.is_running(container):
            return None
        if not mapping:
            mapping = docker.published_ports(ports_of or container)
        for port in ports:  # preferred order
            host_port = mapping.get(port)
            if host_port is None:
                continue
            url = f"http://127.0.0.1:{host_port}"
            try:
                httpx.get(url + "/", timeout=2.0, follow_redirects=False)
                return url
            except httpx.HTTPError:
                continue
        time.sleep(2)
    return None


# ── Expiry and leftovers ─────────────────────────────────────────────────────
def touch(db: Session, product_id: str) -> None:
    """The app is being used: the timer starts again. Called when a check starts and when it finishes."""
    sb = db.get(Sandbox, product_id)
    if sb is not None and sb.status == "running":
        sb.expires_at = datetime.now(UTC) + timedelta(minutes=settings.sandbox_ttl_minutes)
        db.commit()


def _in_use(db: Session, product_id: str) -> bool:
    """A check is queued, running or waiting for the owner: stopping the app now would break it."""
    from ..models import TestRun  # late import: testing depends on the sandbox

    return db.scalars(select(TestRun.id).where(TestRun.product_id == product_id, TestRun.status.in_(("queued", "running", "needs-input"))).limit(1)).first() is not None


def _expire_once() -> None:
    with SessionLocal() as db:
        now = datetime.now(UTC)
        for sb in db.scalars(select(Sandbox).where(Sandbox.status == "running")):
            expires = sb.expires_at.replace(tzinfo=UTC) if sb.expires_at and sb.expires_at.tzinfo is None else sb.expires_at
            if expires and expires <= now:
                if _in_use(db, sb.product_id):  # a check is using it: give it more time instead of stopping it under the check
                    sb.expires_at = now + timedelta(minutes=settings.sandbox_ttl_minutes)
                    db.commit()
                    continue
                product = db.get(Product, sb.product_id)
                if product:
                    stop(db, product, "Stopped after time limit")
                    audit.record(db, "system", "sandbox.expired", "product", product.id)


def cleanup_on_start() -> None:
    """After a restart nothing is trusted to still be running: remove leftovers, reset state."""
    with SessionLocal() as db:
        rows = db.scalars(select(Sandbox).where(Sandbox.status.in_(("building", "starting", "running")))).all()
        for sb in rows:
            sb.status, sb.detail, sb.url, sb.container, sb.expires_at = "stopped", "Stopped by restart", None, None, None
        db.commit()
    if docker.status()[0]:
        try:
            for c in docker.leftover_containers():
                docker.run(["rm", "--force", "--volumes", c])
            for v in docker.leftover_volumes():
                docker.run(["volume", "rm", "--force", v])
            for n in docker.leftover_networks():
                docker.run(["network", "rm", n])
        except (docker.DockerError, OSError, subprocess.TimeoutExpired):
            log.warning("Could not clean up leftover sandbox containers")


class Reaper:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="agnoguard-sandbox-reaper", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(30):
            try:
                _expire_once()
            except Exception:
                log.exception("Sandbox expiry check failed")
            try:
                from ..testing.service import expire_waiting_runs, stop_overdue_runs  # late import: testing depends on sandbox state

                stop_overdue_runs()
                expire_waiting_runs()
            except Exception:
                log.exception("Check time limit failed")
            try:
                from .. import maintenance  # late import: maintenance reads settings and the database

                maintenance.tick()
            except Exception:
                log.exception("Maintenance failed")


reaper = Reaper()
