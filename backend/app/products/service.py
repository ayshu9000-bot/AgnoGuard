import ipaddress
import logging
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from .. import audit, workspace
from ..digests import file_digest, tree_digest
from ..config import settings
from ..jobs import handler
from ..models import Job, Product
from . import discovery, mobile, preflight, source_check
from .intake import GitHubRepo, IntakeError, download_github_archive, safe_extract_zip, validate_mobile_artifact

log = logging.getLogger("agnoguard.products")

APP_TYPE_LABELS = {
    "full-stack": "Full-stack app",
    "web-frontend": "Web app",
    "backend-api": "API service",
    "mobile-app": "Mobile app",
    "mobile-artifact": "Mobile binary",
    "library": "Library",
    "desktop": "Desktop app",
    "unknown": "Unknown",
}


def _progress(db: Session, product: Product, detail: str) -> None:
    product.status = "processing"
    product.status_detail = detail
    db.commit()


@handler("product.intake")
def run_intake(db: Session, job: Job) -> None:
    product = db.get(Product, job.product_id)
    if product is None:
        return
    upload = Path(job.payload["uploadPath"]) if job.payload.get("uploadPath") else None
    try:
        ws = workspace.reset_product_dir(product.id)
        archive = upload
        subdir = None
        src_kind = job.payload["source"]
        if src_kind == "github":
            _progress(db, product, "Downloading")
            archive = ws / "download.zip"
            resolved = download_github_archive(GitHubRepo(job.payload["owner"], job.payload["repo"], job.payload.get("ref")), archive)
            product.repository_ref, subdir = resolved.ref, resolved.subdir
        assert archive is not None
        if src_kind in ("apk", "aab", "ipa"):
            _progress(db, product, f"Validating .{src_kind} package")
            validate_mobile_artifact(archive, src_kind)
            shutil.copy2(archive, ws / f"artifact.{src_kind}")
        _progress(db, product, "Extracting")
        root = safe_extract_zip(archive, ws / "source", unwrap=src_kind not in ("apk", "aab", "ipa"))
        if src_kind == "github":
            archive.unlink(missing_ok=True)
        if src_kind == "zip":  # a .zip that only holds an .apk / .aab / .ipa is that package
            root, nested = source_check.unwrap_nested_package(ws, root)
            if nested:
                _progress(db, product, f"Found a .{nested} package in the .zip")
                product.source_type = nested
        if subdir:  # the link pointed at a folder: analyse just that folder
            folder = (root / subdir).resolve()
            if root.resolve() not in folder.parents or not folder.is_dir():
                raise IntakeError(f"Folder '{subdir}' not found in the repository.")
            root = root / subdir  # unresolved, so it stays relative to the workspace
        _analyze(db, product, root, ws)
        if product.status == "ready":
            audit.record(db, job.owner_id, "product.ready", "product", product.id)
        _explain_upload(db, product, job.owner_id)
        if product.status == "ready":  # nothing is built or tested when no code was found
            _autostart(db, product, job.owner_id)
    except IntakeError as exc:
        _fail(db, product, str(exc))
        _explain_upload(db, product, job.owner_id)
        raise
    except Exception:
        _fail(db, product, "Something went wrong while preparing the source.")
        _explain_upload(db, product, job.owner_id)
        raise
    finally:
        if upload:
            upload.unlink(missing_ok=True)


@handler("product.discover")
def run_discover(db: Session, job: Job) -> None:
    product = db.get(Product, job.product_id)
    if product is None or not product.source_root:
        return
    ws = workspace.product_dir(product.id)
    try:
        _analyze(db, product, ws / product.source_root, ws)
    except Exception:
        _fail(db, product, "Analysis failed.")
        raise
    _explain_upload(db, product, job.owner_id)
    if product.status == "ready":
        _autostart(db, product, job.owner_id)


def confirm_and_start(db: Session, product: Product, user_id: str) -> None:
    """The owner confirmed the pre-flight report: record it, then start what would have started on upload."""
    found = dict(product.discovery or {})
    report = dict(found.get("preflight") or {})
    report["confirmed"] = True
    found["preflight"] = report
    product.discovery = found  # a new dict, so the change is saved
    db.commit()
    _autostart(db, product, user_id)


def _set_checks_pending(db: Session, product: Product, pending: bool) -> None:
    found = dict(product.discovery or {})
    if pending:
        found["checksPending"] = True
    else:
        found.pop("checksPending", None)
    product.discovery = found  # a new dict, so the change is saved
    db.commit()


def start_checks_after_build(db: Session, product: Product, user_id: str) -> bool:
    """The build finished: start the checks that were waiting for it. False when none were."""
    if not (product.discovery or {}).get("checksPending"):
        return False
    _set_checks_pending(db, product, False)
    start_checks(db, product, user_id)
    return True


def _autostart(db: Session, product: Product, user_id: str) -> None:
    """Build first, then test: the checks start once the app has built (at once when nothing needs building)."""
    from ..sandbox.service import build_blocker, maybe_autostart  # late import: sandbox depends on this module's siblings

    if preflight.awaiting_confirmation(product.discovery):
        log.info("Product %s waits for the owner to confirm the pre-flight report", product.id)
        return

    try:
        maybe_autostart(db, product, user_id)
    except Exception:  # the product is ready either way; the sandbox can be started by hand
        log.exception("Sandbox auto-start failed for %s", product.id)

    db.refresh(product)
    if build_blocker(product):
        # Not built yet (or the build failed): nothing is tested. The sandbox starts the checks when it is running.
        if product.sandbox is not None and product.sandbox.status in ("building", "starting"):
            _set_checks_pending(db, product, True)
        return
    start_checks(db, product, user_id)


def start_checks(db: Session, product: Product, user_id: str) -> None:
    """Start the automatic checks (the agent workflow, or the fixed adapters)."""

    if settings.auto_agent_workflow and settings.auto_run_checks:
        try:
            from .. import assessments
            from ..orchestration import autonomous

            latest = assessments.latest(db, product.id)
            checks = list(latest.checks or []) if latest else []
            checks_label = ", ".join(checks) if checks else "qa, security, deployment"
            prompt = f"Conduct a complete automated QA, security, and deployment readiness verification ({checks_label})."
            owner_email = (latest.owner_email if latest else None) or "system@local"
            autonomous.start_autonomous_assessment(
                db,
                product=product,
                task_prompt=prompt,
                owner_email=owner_email,
                user_id=user_id,
                assessment=latest,
                auto_start=True,
            )
            return
        except Exception:
            log.exception("Autonomous agent workflow auto-start failed for %s; falling back to autorun", product.id)

    # Fallback: fixed-adapter auto-run when autonomous agent workflow is disabled or fails to enqueue.
    from ..testing.service import autorun_safely  # late import: testing depends on this module

    autorun_safely(db, product.id, user_id)


def _analyze(db: Session, product: Product, root: Path, ws: Path) -> None:
    _progress(db, product, "Stack & Architecture Discovery Agent analysing source")
    found = discovery.analyze(root)
    found["stackAgent"] = "stack-discovery-agent"
    _progress(db, product, "Upload & Intake Inspector Agent checking package")
    found["sourceIssues"] = source_check.find_issues(found, root)  # what stops a build, found before one is tried
    found["intakeAgent"] = "intake-inspector-agent"
    # The report the owner confirms before testing starts. A re-analysis keeps an earlier confirmation.
    was_confirmed = ((product.discovery or {}).get("preflight") or {}).get("confirmed") is True
    found["preflight"] = preflight.build(root, found, confirmed=was_confirmed or not settings.confirm_before_run)
    product.discovery = found
    product.source_root = root.relative_to(ws).as_posix()
    package = ws / f"artifact.{product.source_type}"  # mobile: the package itself is what ships
    product.source_digest = file_digest(package) if package.is_file() else tree_digest(root)
    # No code: say so and stop here, instead of passing the upload on to the checks and agents.
    reason = source_check.blocking_reason(product.source_type, found)
    product.status = "failed" if reason else "ready"
    product.status_detail = reason[:500] if reason else None
    db.commit()


def _explain_upload(db: Session, product: Product, user_id: str) -> None:
    """Problems with the upload: the AI model (or the built-in rules) explains them. Never fails intake."""
    from .. import explain  # late import: explain imports the sandbox, which imports this module

    try:
        explain.request_intake(db, product, user_id)
    except Exception:
        log.exception("Could not queue the upload explanation for %s", product.id)
        db.rollback()


def _fail(db: Session, product: Product, message: str) -> None:
    db.rollback()
    product.status = "failed"
    product.status_detail = message[:500]
    db.commit()


# ── Targets ──────────────────────────────────────────────────────────────────
_BLOCKED_HOSTS = {"metadata.google.internal", "metadata", "169.254.169.254", "fd00:ec2::254"}


def validate_target_url(url: str) -> str:
    """Accept http(s) URLs to an app the user runs. Blocks credentials-in-URL and cloud metadata."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Use an http:// or https:// URL.")
    if parsed.username or parsed.password:
        raise ValueError("Don't put credentials in the URL.")
    host = parsed.hostname.lower()
    if host in _BLOCKED_HOSTS:
        raise ValueError("This address can't be tested.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None  # a hostname, not an IP literal
    if ip is not None and (ip.is_link_local or ip.is_multicast or ip.is_unspecified):
        raise ValueError("This address can't be tested.")
    return parsed.geturl().rstrip("/")


# ── Where tests point ────────────────────────────────────────────────────────
def live_target(product: Product) -> str | None:
    return product.target_url if product.target_url and product.target_authorized_at else None


def sandbox_url(product: Product) -> str | None:
    sb = product.sandbox
    return sb.url if sb and sb.status == "running" and sb.url else None


def effective_target(product: Product) -> str | None:
    """A live URL the user authorised wins; otherwise the running sandbox."""
    return live_target(product) or sandbox_url(product)


# ── Capabilities ─────────────────────────────────────────────────────────────
def capabilities(product: Product) -> list[dict[str, Any]]:
    """What can be tested right now, and why not when it can't."""
    d = product.discovery or {}
    has_target = effective_target(product) is not None
    is_prod = live_target(product) is not None and product.target_environment == "production"
    app_type = d.get("applicationType")

    def cap(key: str, label: str, status: str, reason: str | None = None) -> dict[str, Any]:
        return {"key": key, "label": label, "status": status, "reason": reason}

    if product.status != "ready":
        return [cap(k, l, "unavailable", "Source not ready") for k, l in (("ui", "UI"), ("api", "API"), ("performance", "Performance"), ("deployment", "Deployment"), ("security", "Security"))]

    from ..sandbox.service import build_blocker  # late import: the sandbox depends on this module's siblings

    if why_not_built := build_blocker(product):
        waiting = [cap(k, l, "needs-build", why_not_built) for k, l in (("ui", "UI"), ("api", "API"), ("performance", "Performance"), ("deployment", "Deployment"))]
        # The security scan reads the source: it never waits for the app to be built.
        security_now = cap("security", "Security", "ready") if product.source_root else cap("security", "Security", "unavailable", "No source")
        return [*waiting, security_now]

    is_mobile = app_type in mobile.MOBILE_TYPES
    ui_blocker = mobile.android_ui_blocker(product.source_type, d) if is_mobile else None
    is_hybrid = mobile.web_part(d)
    ui = (
        (cap("ui", "UI", "needs-target", "Needs sandbox or live URL") if not has_target else cap("ui", "UI", "ready"))  # web part, in a browser
        if is_hybrid
        else (cap("ui", "UI", "unavailable", ui_blocker) if ui_blocker else cap("ui", "UI", "ready"))
        if is_mobile
        else cap("ui", "UI", "needs-target", "Needs sandbox or live URL")
        if not has_target
        else cap("ui", "UI", "unavailable", "No web UI detected")
        if app_type in ("backend-api", "library", "desktop")
        else cap("ui", "UI", "ready")
    )

    has_spec = bool(d.get("apiSpecs") or d.get("runtimeApiSpec"))
    has_backend = d.get("hasBackend")
    api = (
        cap("api", "API", "unavailable", "Frontend-only application (no backend)")
        if has_backend is False and not has_spec
        else cap("api", "API", "needs-target", "Needs the backend's live URL" if is_mobile else "Needs sandbox or live URL")
        if not has_target
        else cap("api", "API", "ready")
        if has_spec
        else cap("api", "API", "needs-spec", "No OpenAPI spec found")
    )

    perf = (
        cap("performance", "Performance", "needs-target", "Needs the backend's live URL" if is_mobile else "Needs sandbox or live URL")
        if not has_target
        else cap("performance", "Performance", "blocked", "Not allowed on production")
        if is_prod
        else cap("performance", "Performance", "ready")
    )
    deploy = (
        cap("deployment", "Deployment", "ready")  # build, signing and release files: no running app needed
        if is_mobile
        else cap("deployment", "Deployment", "needs-target", "Needs sandbox or live URL")
        if not has_target
        else cap("deployment", "Deployment", "blocked", "Not allowed on production")
        if is_prod
        else cap("deployment", "Deployment", "unavailable", "Nothing to deploy")
        if app_type in ("library", "desktop")
        else cap("deployment", "Deployment", "ready")
    )
    # Security scans read the source, so they need no running app (and work for libraries and desktop apps too).
    security = cap("security", "Security", "ready") if product.source_root else cap("security", "Security", "unavailable", "No source")
    return [ui, api, perf, deploy, security]
