"""Sandbox lifecycle: build the image, start the container, wait for it to answer, stop it.

The product's code runs only inside the container (see docker.run_args for the limits).
A sandbox stops by itself after `sandbox_ttl_minutes`.
"""

import logging
import shutil
import subprocess
import threading
import time
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import assessments, audit, product_settings, workspace
from ..config import settings
from ..db import SessionLocal
from ..jobs import JobCancelled, enqueue, handler
from ..models import Job, Product, Sandbox, utcnow
from ..testing.adapters.base import run_process
from ..testing.redact import redact
from . import docker
from .recipe import DOCKERIGNORE, Unsupported, plan

log = logging.getLogger("agnoguard.sandbox")

RUNTIME_CHECKS = {"ui", "api", "performance", "deployment"}
NO_WEB_SERVER = {"library", "desktop"}
ACTIVE = ("building", "starting")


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


def running_url(product: Product) -> str | None:
    sb = product.sandbox
    return sb.url if sb and sb.status == "running" and sb.url else None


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
        _teardown(sb)
    if sb is None:
        sb = Sandbox(product_id=product.id)
        db.add(sb)
    sb.status, sb.detail, sb.url, sb.container, sb.started_at, sb.expires_at = "building", "Queued", None, None, None, None
    db.commit()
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
        docker.remove(container_name(product_id), image_name(product_id))
    except (docker.DockerError, OSError, subprocess.TimeoutExpired):
        pass
    shutil.rmtree(settings.sandbox_dir / product_id, ignore_errors=True)


def _teardown(sb: Sandbox) -> None:
    """Remove the container. The image is kept so a restart is fast; it goes with the product."""
    try:
        docker.remove(container_name(sb.product_id))
    except (docker.DockerError, OSError, subprocess.TimeoutExpired):
        log.warning("Could not remove sandbox container for %s", sb.product_id)


def maybe_autostart(db: Session, product: Product, user_id: str) -> None:
    """Start the sandbox when the latest assessment needs a running app and no live URL is set."""
    if not settings.sandbox_autostart or product.status != "ready" or product.target_url:
        return
    if (product.discovery or {}).get("applicationType") in NO_WEB_SERVER:
        return  # nothing to run; app checks are skipped for these
    current = assessments.latest(db, product.id)
    if current is None or not RUNTIME_CHECKS & set(current.checks):
        return
    if product.sandbox and product.sandbox.status in (*ACTIVE, "running"):
        return
    if not docker.status()[0]:
        return
    try:
        start(db, product, user_id)
    except (SandboxError, Unsupported):
        pass


def logs(product: Product) -> str:
    """Build log + recent container output, secrets redacted."""
    parts = []
    build_log = settings.sandbox_dir / product.id / "build.log"
    if build_log.exists():
        parts.append("── Build ──\n" + build_log.read_text(encoding="utf-8", errors="replace")[-40_000:])
    sb = product.sandbox
    if sb and sb.container and sb.status in ("starting", "running"):
        try:
            parts.append("── App ──\n" + docker.logs(sb.container))
        except (docker.DockerError, OSError, subprocess.TimeoutExpired):
            pass
    else:
        app_log = settings.sandbox_dir / product.id / "app.log"
        if app_log.exists():
            parts.append("── App ──\n" + app_log.read_text(encoding="utf-8", errors="replace"))
    return product_secrets_redacted(product.id, redact("\n\n".join(parts), limit=60_000) or "")


def product_secrets_redacted(product_id: str, text: str) -> str:
    """Remove the product's own secret values (an app may print its settings)."""
    with SessionLocal() as s:
        return product_settings.redact_known(text, product_settings.secret_values(s, product_id))


# ── The job ──────────────────────────────────────────────────────────────────
def _set(db: Session, sb: Sandbox, status: str, detail: str | None) -> None:
    sb.status, sb.detail = status, detail
    db.commit()
    if status == "failed":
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


@handler("sandbox.up")
def bring_up(db: Session, job: Job) -> None:
    product = db.get(Product, job.product_id)
    sb = product.sandbox if product else None
    if product is None or sb is None or sb.status not in ACTIVE:
        return
    work = _dir(product.id)
    root = workspace.product_dir(product.id) / (product.source_root or "")

    try:
        recipe = plan(root, product.discovery or {})
    except Unsupported as exc:
        _set(db, sb, "failed", str(exc))
        return

    sb.recipe = recipe.kind
    context = root / recipe.subdir if recipe.subdir else root  # the app's own folder
    if recipe.dockerfile is not None:
        dockerfile = work / "Dockerfile"
        dockerfile.write_text(recipe.dockerfile, encoding="utf-8")
        (work / "Dockerfile.dockerignore").write_text(DOCKERIGNORE, encoding="utf-8")
    else:
        dockerfile = context / "Dockerfile"

    image, name = image_name(product.id), container_name(product.id)
    _set(db, sb, "building", "Building")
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
    if result.exit_code != 0:
        _set(db, sb, "failed", "Build failed · see logs")
        return

    _set(db, sb, "starting", "Starting")
    if not _still_wanted(product.id):
        _abandon(product.id)
    user_env = product_settings.values(db, product.id, "app")
    env_file = docker.write_env_file(work / "app.env", user_env) if user_env else None
    try:
        out = docker.run(docker.run_args(image, name, product.id, recipe.ports, recipe.env, env_file))
    finally:
        if env_file:
            env_file.unlink(missing_ok=True)  # the container has its copy; don't keep secrets on disk
    if out.returncode != 0:
        (work / "app.log").write_text(out.stderr, encoding="utf-8")
        _set(db, sb, "failed", "Container didn't start · see logs")
        return
    sb.container = name
    db.commit()

    url = _wait_healthy(name, recipe.ports, job.id)
    if not _still_wanted(product.id):
        _abandon(product.id)
    if url is None:
        try:
            (work / "app.log").write_text(docker.logs(name), encoding="utf-8")
        except (docker.DockerError, OSError, subprocess.TimeoutExpired):
            pass
        docker.remove(name)
        sb.container = None
        _set(db, sb, "failed", "App didn't respond · see logs")
        return

    now = utcnow()
    sb.url, sb.started_at, sb.expires_at = url, now, now + timedelta(minutes=settings.sandbox_ttl_minutes)
    _set(db, sb, "running", recipe.note)
    audit.record(db, job.owner_id, "sandbox.running", "product", product.id, {"recipe": recipe.kind, "url": url})
    from ..testing.service import autorun_safely  # late import: testing depends on sandbox state

    autorun_safely(db, product.id, job.owner_id)


def _wait_healthy(container: str, ports: list[int], job_id: str) -> str | None:
    """Any HTTP response on a published port counts as up (an app may answer 404 at /)."""
    deadline = time.monotonic() + settings.sandbox_health_timeout_s
    mapping: dict[int, int] = {}
    while time.monotonic() < deadline:
        if _cancelled(job_id) or not docker.is_running(container):
            return None
        if not mapping:
            mapping = docker.published_ports(container)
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
def _expire_once() -> None:
    with SessionLocal() as db:
        now = datetime.now(UTC)
        for sb in db.scalars(select(Sandbox).where(Sandbox.status == "running")):
            expires = sb.expires_at.replace(tzinfo=UTC) if sb.expires_at and sb.expires_at.tzinfo is None else sb.expires_at
            if expires and expires <= now:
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
                docker.run(["rm", "--force", c])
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


reaper = Reaper()
