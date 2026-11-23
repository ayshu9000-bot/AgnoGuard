import ipaddress
import logging
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from .. import audit, workspace
from ..jobs import handler
from ..models import Job, Product
from . import discovery
from .intake import GitHubRepo, IntakeError, download_github_archive, safe_extract_zip

log = logging.getLogger("agnoguard.products")

APP_TYPE_LABELS = {
    "full-stack": "Full-stack app",
    "web-frontend": "Web app",
    "backend-api": "API service",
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
        if job.payload["source"] == "github":
            _progress(db, product, "Downloading")
            archive = ws / "download.zip"
            resolved = download_github_archive(GitHubRepo(job.payload["owner"], job.payload["repo"], job.payload.get("ref")), archive)
            product.repository_ref, subdir = resolved.ref, resolved.subdir
        assert archive is not None
        _progress(db, product, "Extracting")
        root = safe_extract_zip(archive, ws / "source")
        if job.payload["source"] == "github":
            archive.unlink(missing_ok=True)
        if subdir:  # the link pointed at a folder: analyse just that folder
            folder = (root / subdir).resolve()
            if root.resolve() not in folder.parents or not folder.is_dir():
                raise IntakeError(f"Folder '{subdir}' not found in the repository.")
            root = root / subdir  # unresolved, so it stays relative to the workspace
        _analyze(db, product, root, ws)
        audit.record(db, job.owner_id, "product.ready", "product", product.id)
        _autostart(db, product, job.owner_id)
    except IntakeError as exc:
        _fail(db, product, str(exc))
        raise
    except Exception:
        _fail(db, product, "Something went wrong while preparing the source.")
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
    _autostart(db, product, job.owner_id)


def _autostart(db: Session, product: Product, user_id: str) -> None:
    from ..sandbox.service import maybe_autostart  # late import: sandbox depends on this module's siblings

    try:
        maybe_autostart(db, product, user_id)
    except Exception:  # the product is ready either way; the sandbox can be started by hand
        log.exception("Sandbox auto-start failed for %s", product.id)
    # Checks that read only the source (security) don't wait for an app.
    from ..testing.service import autorun_safely  # late import: testing depends on this module

    autorun_safely(db, product.id, user_id)


def _analyze(db: Session, product: Product, root: Path, ws: Path) -> None:
    _progress(db, product, "Analysing")
    product.discovery = discovery.analyze(root)
    product.source_root = root.relative_to(ws).as_posix()
    product.status = "ready"
    product.status_detail = None
    db.commit()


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

    ui = (
        cap("ui", "UI", "needs-target", "Needs sandbox or live URL")
        if not has_target
        else cap("ui", "UI", "unavailable", "No web UI detected")
        if app_type in ("backend-api", "library", "desktop")
        else cap("ui", "UI", "ready")
    )

    has_spec = bool(d.get("apiSpecs") or d.get("runtimeApiSpec"))
    api = (
        cap("api", "API", "needs-target", "Needs sandbox or live URL")
        if not has_target
        else cap("api", "API", "ready")
        if has_spec
        else cap("api", "API", "needs-spec", "No OpenAPI spec found")
    )

    perf = (
        cap("performance", "Performance", "needs-target", "Needs sandbox or live URL")
        if not has_target
        else cap("performance", "Performance", "blocked", "Not allowed on production")
        if is_prod
        else cap("performance", "Performance", "ready")
    )
    deploy = (
        cap("deployment", "Deployment", "needs-target", "Needs sandbox or live URL")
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
