from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, reports
from ..db import get_db
from ..models import Product, TestResult, TestRun
from ..schemas import Camel, ListResponse
from ..security import User, current_user
from ..testing import evidence
from ..testing.service import RunRequestError, cancel_run, create_run
from .products import get_owned

router = APIRouter(tags=["testing"])


class RunIn(Camel):
    capability: Literal["ui", "api", "performance", "security", "deployment"]
    options: dict[str, Any] = Field(default_factory=dict)
    approved: bool = False


class ResultOut(Camel):
    id: str
    name: str
    capability: str
    status: str
    severity: str | None
    code: str | None
    description: str | None
    expected: str | None
    actual: str | None
    reproduction: str | None
    evidence: list[str]
    screenshot: str | None
    error: str | None
    duration_ms: int | None
    tool_version: str | None
    executed_at: datetime


class RunOut(Camel):
    id: str
    product_id: str
    assessment_id: str | None
    capability: str
    status: str
    status_detail: str | None
    target_url: str
    options: dict[str, Any]
    approved_by: str | None
    tool: str | None
    tool_version: str | None
    summary: dict[str, Any] | None
    metrics: dict[str, Any] | None
    artifacts: list[dict[str, Any]]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RunDetailOut(RunOut):
    results: list[ResultOut]


def _utc(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt and dt.tzinfo is None else dt


def run_out(run: TestRun) -> RunOut:
    out = RunOut.model_validate(run)
    out.created_at, out.started_at, out.finished_at = _utc(run.created_at), _utc(run.started_at), _utc(run.finished_at)  # type: ignore[assignment]
    return out


def get_owned_run(db: Session, run_id: str, user: User) -> TestRun:
    run = db.get(TestRun, run_id)
    if run is None:  # one shared workspace, as for products
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found.")
    return run


@router.post("/products/{product_id}/test-runs", response_model=RunOut, status_code=status.HTTP_201_CREATED)
def start_run(product_id: str, body: RunIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> RunOut:
    product = get_owned(db, product_id, user)
    try:
        run = create_run(db, product, body.capability, body.options, body.approved, user)
    except RunRequestError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit.record(
        db, user.id, "testing.run.start", "test_run", run.id,
        {"capability": run.capability, "target": run.target_url, "approved": run.approved_by is not None}, request,
    )  # fmt: skip
    return run_out(run)


@router.get("/products/{product_id}/test-runs", response_model=ListResponse[RunOut])
def list_runs(product_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ListResponse[RunOut]:
    get_owned(db, product_id, user)
    runs = db.scalars(select(TestRun).where(TestRun.product_id == product_id).order_by(TestRun.created_at.desc()).limit(50)).all()
    return ListResponse(items=[run_out(r) for r in runs], total=len(runs))


class RunRowOut(RunOut):
    product_name: str


@router.get("/test-runs", response_model=ListResponse[RunRowOut])
def list_all_runs(
    capability: Literal["ui", "api", "performance", "security", "deployment"] | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
) -> ListResponse[RunRowOut]:
    """Latest runs across all products, newest first. Optionally one check only."""
    query = select(TestRun, Product.name).join(Product, Product.id == TestRun.product_id).order_by(TestRun.created_at.desc()).limit(100)
    if capability:
        query = query.where(TestRun.capability == capability)
    rows = db.execute(query).all()
    items = [RunRowOut(**run_out(r).model_dump(), product_name=name) for r, name in rows]
    return ListResponse(items=items, total=len(items))


@router.get("/test-runs/{run_id}", response_model=RunDetailOut)
def get_run(run_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> RunDetailOut:
    run = get_owned_run(db, run_id, user)
    results = db.scalars(select(TestResult).where(TestResult.run_id == run.id)).all()
    order = {"failed": 0, "error": 1, "blocked": 2, "unsupported": 3, "inconclusive": 4, "skipped": 5, "passed": 6}
    results = sorted(results, key=lambda r: (order.get(r.status, 9), r.name))
    return RunDetailOut(**run_out(run).model_dump(), results=[ResultOut.model_validate(r) for r in results])


@router.post("/test-runs/{run_id}/cancel", response_model=RunOut)
def cancel(run_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> RunOut:
    run = get_owned_run(db, run_id, user)
    try:
        cancel_run(db, run)
    except RunRequestError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit.record(db, user.id, "testing.run.cancel", "test_run", run.id, request=request)
    if run.status == "cancelled":  # a queued run ends right away; a running one reports when it stops
        reports.maybe_build_safely(db, run.product_id, user.id)
    return run_out(run)


@router.get("/test-runs/{run_id}/artifacts/{name}")
def download_artifact(run_id: str, name: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> FileResponse:
    run = get_owned_run(db, run_id, user)
    if not any(a["name"] == name for a in run.artifacts):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    path = evidence.artifact_path(run.id, name)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    # Always download as plain data; never render tool output in the browser.
    media = "image/png" if name.endswith(".png") else "image/jpeg" if name.endswith(".jpg") else "application/octet-stream"
    return FileResponse(path, media_type=media, filename=name, headers={"X-Content-Type-Options": "nosniff"})
