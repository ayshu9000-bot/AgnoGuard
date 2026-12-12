import secrets
from datetime import UTC
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import access, assessments, audit, explain, product_settings, reports, workspace
from ..config import settings
from ..db import get_db
from ..jobs import enqueue
from ..models import Assessment, Job, Product, ProductMember, TestRun, utcnow
from ..models import User as UserRow
from ..testing import evidence
from ..products.intake import IntakeError, parse_github_url
from ..products.service import APP_TYPE_LABELS, capabilities, validate_target_url
from .. import run_check
from ..products import mobile, preflight, service
from ..products.upload_check import problem_with_disk, problem_with_upload
from ..schemas import (
    AssessmentIn,
    AssessmentOut,
    Environment,
    GitHubProductIn,
    ListResponse,
    PendingTargetOut,
    ProductAccessIn,
    ProductAccessOut,
    ProductOut,
    ProductSettingIn,
    ProductSettingOut,
    ProductSettingsOut,
    RiskTier,
    SandboxOut,
    TargetApprovalIn,
    TargetIn,
    TargetOut,
)
from ..sandbox import docker
from ..sandbox import service as sandbox
from ..security import User, current_user, require_admin
from ..testing.service import ACTIVE, WAITING, autorun_safely

router = APIRouter(prefix="/products", tags=["products"])

_CHUNK = 1024 * 1024


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


def to_out(db: Session, p: Product) -> ProductOut:
    d = p.discovery or {}
    target = None
    pending = None
    if p.target_url and not p.target_authorized_at and p.target_environment:
        pending = PendingTargetOut(url=p.target_url, environment=p.target_environment)
    if p.target_url and p.target_authorized_at and p.target_environment:
        authorized_at = p.target_authorized_at
        if authorized_at.tzinfo is None:
            authorized_at = authorized_at.replace(tzinfo=UTC)
        target = TargetOut(url=p.target_url, environment=p.target_environment, authorized_at=authorized_at)
    registered = p.registered_at if p.registered_at.tzinfo else p.registered_at.replace(tzinfo=UTC)
    return ProductOut(
        id=p.id,
        name=p.name,
        product_type=APP_TYPE_LABELS.get(d.get("applicationType", ""), "Analysing…" if p.status != "failed" else "—"),
        environment=p.environment,
        risk_tier=p.risk_tier,
        repository_url=p.repository_url,
        registered_at=registered,
        source_type=p.source_type,
        status=p.status,
        status_detail=p.status_detail,
        discovery=p.discovery,
        target=target,
        pending_target=pending,
        restricted=p.restricted,
        capabilities=capabilities(p),
        assessment=_assessment_out(db, p),
        sandbox=sandbox_out(db, p),
        source_issues=d.get("sourceIssues") or [],
        intake_explanation=(
            explain.out(explain.latest(db, p.id, "intake")) if (d.get("sourceIssues") or p.status == "failed") else None
        ),
    )


def _utc(dt):
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def sandbox_out(db: Session, p: Product) -> SandboxOut:
    available, why = docker.status()
    sb = p.sandbox
    app_type = (p.discovery or {}).get("applicationType")
    needed = sandbox.needs_web_server(p.discovery)
    if not needed and (sb is None or sb.status != "running"):
        issues = (p.discovery or {}).get("sourceIssues") or []
        blocking = next((i for i in issues if i.get("severity") in ("error", "info")), None)
        reason = (
            f"Nothing to build · {blocking['title']}"
            if blocking and app_type not in ("mobile-app", "mobile-artifact")
            else
            "Desktop app · no web server to run"
            if app_type == "desktop"
            else "Mobile app · test its backend with a Live URL"
            if app_type in ("mobile-app", "mobile-artifact")
            else "No web server to run"
        )
        return SandboxOut(available=available, needed=False, status="none", detail=reason, recipe=None, url=None, started_at=None, expires_at=None)
    if sb is None:
        return SandboxOut(available=available, needed=True, status="none", detail=None if available else why, recipe=None, url=None, started_at=None, expires_at=None)
    return SandboxOut(
        available=available,
        needed=needed,
        status=sb.status,
        detail=sb.detail,
        recipe=sb.recipe,
        url=sb.url if sb.status == "running" else None,
        started_at=_utc(sb.started_at),
        expires_at=_utc(sb.expires_at),
        backend_url=sandbox.backend_url(p),
        full_stack=sandbox.companion_info(p.id) is not None,
        # Only for the current failure: a stale explanation from an earlier build isn't shown.
        explanation=explain.out(explain.latest(db, p.id)) if sb.status == "failed" else None,
    )


def _assessment_out(db: Session, p: Product) -> AssessmentOut | None:
    a = assessments.latest(db, p.id)
    return AssessmentOut.model_validate(assessments.describe(db, p, a)) if a else None


def get_owned(db: Session, product_id: str, user: User) -> Product:
    """Enforces tenant isolation and access checks."""
    from ..iam.dependencies import verify_tenant_boundary
    product = db.get(Product, product_id, execution_options=access.UNFILTERED)
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found.")
    verify_tenant_boundary(user, getattr(product, "organization_id", None))
    # The filtered query is what decides for a restricted product.
    if db.scalar(select(Product.id).where(Product.id == product_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found.")
    return product


@router.get("", response_model=ListResponse[ProductOut])
def list_products(db: Session = Depends(get_db), user: User = Depends(current_user)) -> ListResponse[ProductOut]:
    from ..iam.roles import EnterpriseRole
    stmt = select(Product)
    if user.role not in (EnterpriseRole.PLATFORM_ADMIN.value, "admin"):
        user_org = getattr(user, "organization_id", None) or "org_default"
        stmt = stmt.where(Product.organization_id == user_org)
    rows = db.scalars(stmt.options(selectinload(Product.sandbox)).order_by(Product.registered_at.desc())).all()
    assessments.prefetch(db, [p.id for p in rows])
    try:
        return ListResponse(items=[to_out(db, p) for p in rows], total=len(rows))
    finally:
        assessments.release(db)


@router.get("/{product_id}", response_model=ProductOut)
def get_product(product_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    return to_out(db, get_owned(db, product_id, user))


@router.post("/zip", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
async def register_zip(
    request: Request,
    file: Annotated[UploadFile, File()],
    name: Annotated[str, Form(min_length=1, max_length=120)],
    checks: Annotated[str, Form(max_length=100, description="Comma separated, e.g. api,security")],
    owner_email: Annotated[str, Form(alias="ownerEmail", max_length=254)],
    environment: Annotated[Environment, Form()] = "development",
    risk_tier: Annotated[RiskTier, Form(alias="riskTier")] = "tier_3",
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> ProductOut:
    try:
        picked = assessments.normalize_checks(checks.split(","))
        email = assessments.normalize_email(owner_email)
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    filename_lower = (file.filename or "").lower()
    allowed_exts = tuple(f".{f.lower().lstrip('.')}" for f in settings.upload_formats)
    matched_ext = next((e for e in allowed_exts if filename_lower.endswith(e)), None)
    if not matched_ext:
        raise _unprocessable(f"Upload one of: {', '.join(allowed_exts)}.")
    if low_disk := problem_with_disk(settings.uploads_dir, settings.min_free_disk_mb):
        raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, low_disk)

    ext = matched_ext.lstrip(".")
    limit = settings.max_upload_mb * 1024 * 1024
    upload_path = settings.uploads_dir / f"{secrets.token_hex(12)}.{ext}"
    size = 0
    try:
        with open(upload_path, "wb") as out:
            while chunk := await file.read(_CHUNK):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"File is larger than {settings.max_upload_mb} MB.")
                out.write(chunk)
        if why := problem_with_upload(upload_path, ext):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, why)
    except HTTPException:
        upload_path.unlink(missing_ok=True)
        raise

    product = Product(
        name=name.strip(),
        organization_id=user.organization_id or "org_default",
        environment=environment,
        risk_tier=risk_tier,
        source_type=ext,
        owner_id=user.id,
        status="queued",
        status_detail="Queued",
    )
    db.add(product)
    db.commit()
    assessment = assessments.create(db, product, picked, email, user.id)
    enqueue(db, "product.intake", user.id, product.id, {"source": ext, "uploadPath": str(upload_path)})
    audit.record(db, user.id, "product.register", "product", product.id, {"source": ext, "bytes": size}, request)
    audit.record(db, user.id, "assessment.create", "assessment", assessment.id, {"checks": picked}, request)
    return to_out(db, product)


@router.post("/github", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
def register_github(
    body: GitHubProductIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> ProductOut:
    try:
        repo = parse_github_url(body.repository_url)
        picked = assessments.normalize_checks(list(body.checks))
    except (IntakeError, ValueError) as exc:
        raise _unprocessable(str(exc)) from exc

    product = Product(
        name=(body.name or repo.repo).strip(),
        organization_id=user.organization_id or "org_default",
        environment=body.environment,
        risk_tier=body.risk_tier,
        source_type="github",
        repository_url=repo.url,
        repository_ref=repo.ref,
        owner_id=user.id,
        status="queued",
        status_detail="Queued",
    )
    db.add(product)
    db.commit()
    assessment = assessments.create(db, product, picked, body.owner_email, user.id)
    enqueue(db, "product.intake", user.id, product.id, {"source": "github", "owner": repo.owner, "repo": repo.repo, "ref": repo.ref})
    audit.record(db, user.id, "product.register", "product", product.id, {"source": "github", "url": repo.url}, request)
    audit.record(db, user.id, "assessment.create", "assessment", assessment.id, {"checks": picked}, request)
    return to_out(db, product)


@router.post("/{product_id}/assessments", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
def new_assessment(
    product_id: str,
    body: AssessmentIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> ProductOut:
    product = get_owned(db, product_id, user)
    try:
        picked = assessments.normalize_checks(list(body.checks))
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    assessment = assessments.create(db, product, picked, body.owner_email, user.id)
    audit.record(db, user.id, "assessment.create", "assessment", assessment.id, {"checks": picked}, request)
    sandbox.maybe_autostart(db, product, user.id)
    autorun_safely(db, product.id, user.id)  # app already reachable: start right away
    return to_out(db, product)


@router.post("/{product_id}/sandbox", response_model=ProductOut)
def start_sandbox(product_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    product = get_owned(db, product_id, user)
    try:
        sandbox.start(db, product, user.id)
    except sandbox.SandboxError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit.record(db, user.id, "sandbox.start", "product", product.id, request=request)
    return to_out(db, product)


@router.delete("/{product_id}/sandbox", response_model=ProductOut)
def stop_sandbox(product_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    product = get_owned(db, product_id, user)
    sandbox.stop(db, product)
    audit.record(db, user.id, "sandbox.stop", "product", product.id, request=request)
    return to_out(db, product)


@router.get("/{product_id}/run-check")
def run_check_report(product_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """What would stop this app from being built or tested on this computer, before anything starts."""
    product = get_owned(db, product_id, user)
    d = product.discovery or {}
    on_emulator = d.get("applicationType") in mobile.MOBILE_TYPES and not mobile.web_part(d)
    checks = run_check.mobile_checks() if on_emulator else run_check.build_checks()
    return {"target": "android" if on_emulator else "docker", **run_check.report(checks)}


# ── Per-product settings ─────────────────────────────────────────────────────
def _settings_out(db: Session, product: Product) -> ProductSettingsOut:
    items = [ProductSettingOut.model_validate(product_settings.describe(r)) for r in product_settings.rows(db, product.id)]
    have = {i.name for i in items if i.scope == "app"}
    wanted = (product.discovery or {}).get("envVars", [])
    sb = product.sandbox
    # Running containers keep the environment they started with.
    changed = bool(sb and sb.status == "running" and sb.started_at and any(
        _utc(r.updated_at) > _utc(sb.started_at) for r in product_settings.rows(db, product.id, "app")
    ))  # fmt: skip
    login_fields = [{"name": k, "description": v} for k, v in product_settings.LOGIN_FIELDS.items()]
    return ProductSettingsOut(items=items, suggested=[n for n in wanted if n not in have], restart_needed=changed, login_fields=login_fields)


@router.get("/{product_id}/settings", response_model=ProductSettingsOut)
def list_settings(product_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductSettingsOut:
    return _settings_out(db, get_owned(db, product_id, user))


@router.put("/{product_id}/settings", response_model=ProductSettingsOut)
def put_setting(product_id: str, body: ProductSettingIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductSettingsOut:
    product = get_owned(db, product_id, user)
    try:
        row = product_settings.put(db, product, body.scope, body.name, body.value, body.secret)
    except product_settings.SettingError as exc:
        raise _unprocessable(str(exc)) from exc
    # Name only: the value never goes into the audit log.
    audit.record(db, user.id, "product.setting.put", "product", product.id, {"scope": row.scope, "name": row.name, "secret": row.secret}, request)
    return _settings_out(db, product)


@router.delete("/{product_id}/settings/{scope}/{name}", response_model=ProductSettingsOut)
def delete_setting(product_id: str, scope: str, name: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductSettingsOut:
    product = get_owned(db, product_id, user)
    if not product_settings.delete(db, product.id, scope, name):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Setting not found.")
    audit.record(db, user.id, "product.setting.delete", "product", product.id, {"scope": scope, "name": name}, request)
    return _settings_out(db, product)


@router.post("/{product_id}/sandbox/explain", response_model=ProductOut)
def explain_sandbox(product_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    """Ask the AI model (again) why the sandbox failed."""
    product = get_owned(db, product_id, user)
    if not product.sandbox or product.sandbox.status != "failed":
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing to explain: the sandbox hasn't failed.")
    explain.request(db, product, user.id, force=True)  # AI when it works, built-in rules otherwise
    audit.record(db, user.id, "sandbox.explain", "product", product.id, request=request)
    return to_out(db, product)


@router.post("/{product_id}/source/explain", response_model=ProductOut)
def explain_source(product_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    """Ask the AI model (again) what is wrong with the upload."""
    product = get_owned(db, product_id, user)
    if not (product.discovery or {}).get("sourceIssues") and product.status != "failed":
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing to explain: no problem was found with the upload.")
    explain.request_intake(db, product, user.id, force=True)  # AI when it works, built-in rules otherwise
    audit.record(db, user.id, "source.explain", "product", product.id, request=request)
    return to_out(db, product)


@router.get("/{product_id}/sandbox/logs", response_class=PlainTextResponse)
def sandbox_logs(
    product_id: str,
    stream: str = Query("all", pattern="^(all|frontend|backend)$"),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> PlainTextResponse:
    product = get_owned(db, product_id, user)
    # Plain text with nosniff: app output is never rendered as HTML.
    return PlainTextResponse(sandbox.logs(product, stream=stream), headers={"X-Content-Type-Options": "nosniff"})


@router.get("/{product_id}/sandbox/activity")
def sandbox_activity(product_id: str, full: bool = Query(False), db: Session = Depends(get_db), user: User = Depends(current_user)) -> JSONResponse:
    """The live view of a build: status, step trail and log. Polled while a build runs."""
    product = get_owned(db, product_id, user)
    return JSONResponse(sandbox.activity(product, full=full), headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


@router.post("/{product_id}/rediscover", response_model=ProductOut)
def rediscover(product_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    product = get_owned(db, product_id, user)
    if product.status in ("queued", "processing"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Already in progress.")
    if not product.source_root:
        raise HTTPException(status.HTTP_409_CONFLICT, "No source to analyse.")
    product.status, product.status_detail = "queued", "Queued"
    db.commit()
    enqueue(db, "product.discover", user.id, product.id)
    audit.record(db, user.id, "product.rediscover", "product", product.id, request=request)
    return to_out(db, product)


@router.post("/{product_id}/confirm", response_model=ProductOut)
def confirm_preflight(product_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    """The owner confirms the pre-flight report: building and testing start now."""
    product = get_owned(db, product_id, user)
    if product.status != "ready":
        raise HTTPException(status.HTTP_409_CONFLICT, "The upload isn't ready to be confirmed.")
    if not preflight.awaiting_confirmation(product.discovery):
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing is waiting for confirmation.")
    service.confirm_and_start(db, product, user.id)
    audit.record(db, user.id, "product.preflight.confirm", "product", product.id, request=request)
    return to_out(db, product)


def _no_runs_waiting(db: Session, product_id: str) -> None:
    """A run reads the target when it starts: changing it first would send the run somewhere else
    and file its results under the wrong build."""
    if db.scalars(select(TestRun.id).where(TestRun.product_id == product_id, TestRun.status.in_((*ACTIVE, WAITING)))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Cancel running tests before changing the live URL.")


@router.put("/{product_id}/target", response_model=ProductOut)
def set_target(
    product_id: str,
    body: TargetIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> ProductOut:
    product = get_owned(db, product_id, user)
    _no_runs_waiting(db, product.id)
    try:
        url = validate_target_url(body.url)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    # An admin's own entry is authorised at once. Anyone else's waits for an admin, because the
    # address is then reachable by tests and the Workbench (it could be an internal system).
    approved = user.role in access.ADMIN_ROLES or not settings.live_url_needs_approval
    product.target_url = url
    product.target_environment = body.environment
    product.target_requested_by = user.id
    product.target_authorized_at = utcnow() if approved else None
    product.target_authorized_by = user.id if approved else None
    db.commit()
    action = "product.target.authorize" if approved else "product.target.request"
    audit.record(db, user.id, action, "product", product.id, {"url": url, "environment": body.environment}, request)
    if approved:
        autorun_safely(db, product.id, user.id)
    return to_out(db, product)


@router.post("/{product_id}/target/approve", response_model=ProductOut)
def approve_target(product_id: str, body: TargetApprovalIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)) -> ProductOut:
    product = get_owned(db, product_id, user)
    if not product.target_url or product.target_authorized_at:
        raise HTTPException(status.HTTP_409_CONFLICT, "No live URL is waiting for approval.")
    if body.url != product.target_url:  # approve what was read, not what replaced it meanwhile
        raise HTTPException(status.HTTP_409_CONFLICT, "The URL changed since you looked. Check it again.")
    _no_runs_waiting(db, product.id)
    product.target_authorized_at = utcnow()
    product.target_authorized_by = user.id
    db.commit()
    audit.record(db, user.id, "product.target.authorize", "product", product.id, {"url": product.target_url, "requestedBy": product.target_requested_by}, request)
    autorun_safely(db, product.id, user.id)
    return to_out(db, product)


@router.get("/{product_id}/access", response_model=ProductAccessOut)
def get_access(product_id: str, db: Session = Depends(get_db), user: User = Depends(require_admin)) -> ProductAccessOut:
    product = get_owned(db, product_id, user)
    members = db.scalars(select(ProductMember.user_id).where(ProductMember.product_id == product.id)).all()
    return ProductAccessOut(restricted=product.restricted, member_ids=sorted(members))


@router.put("/{product_id}/access", response_model=ProductAccessOut)
def set_access(product_id: str, body: ProductAccessIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)) -> ProductAccessOut:
    product = get_owned(db, product_id, user)
    wanted = sorted(set(body.member_ids))
    if wanted and len(db.scalars(select(UserRow.id).where(UserRow.id.in_(wanted))).all()) != len(wanted):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "One of these users doesn't exist.")
    db.query(ProductMember).filter(ProductMember.product_id == product.id).delete()
    db.add_all(ProductMember(product_id=product.id, user_id=member) for member in wanted)
    product.restricted = body.restricted
    db.commit()
    audit.record(db, user.id, "product.access", "product", product.id, {"restricted": body.restricted, "members": wanted}, request)
    return ProductAccessOut(restricted=product.restricted, member_ids=wanted)


@router.delete("/{product_id}/target", response_model=ProductOut)
def clear_target(product_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    product = get_owned(db, product_id, user)
    _no_runs_waiting(db, product.id)
    product.target_url = product.target_environment = product.target_authorized_at = product.target_authorized_by = None
    product.target_requested_by = None
    db.commit()
    audit.record(db, user.id, "product.target.remove", "product", product.id, request=request)
    sandbox.maybe_autostart(db, product, user.id)
    return to_out(db, product)


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product(product_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> None:
    product = get_owned(db, product_id, user)
    if product.status in ("queued", "processing"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Wait until processing finishes.")
    runs = db.scalars(select(TestRun).where(TestRun.product_id == product.id)).all()
    if any(r.status in ("queued", "running") for r in runs):
        raise HTTPException(status.HTTP_409_CONFLICT, "Cancel running tests first.")
    run_ids = [r.id for r in runs]
    assessment_ids = list(db.scalars(select(Assessment.id).where(Assessment.product_id == product.id)))
    sandbox.stop(db, product)
    for job in db.scalars(select(Job).where(Job.product_id == product.id)):
        db.delete(job)
    db.delete(product)  # results and runs cascade in the database
    db.commit()
    workspace.remove_product_dir(product_id)
    sandbox.destroy(product_id)
    for run_id in run_ids:
        evidence.remove_run(run_id)
    for assessment_id in assessment_ids:
        reports.remove_assessment(assessment_id)
    audit.record(db, user.id, "product.delete", "product", product_id, {"name": product.name}, request)
