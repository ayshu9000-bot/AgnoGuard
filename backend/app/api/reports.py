from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import assessments, audit, execution, reports, workflows
from ..db import get_db
from ..models import Assessment, Product, Report, TestRun
from ..schemas import Camel, ProductOut, ReportOut
from ..security import User, current_user
from ..testing.service import autorun_safely
from .products import to_out

router = APIRouter(tags=["reports"])

# The report is our own escaped HTML, but it quotes text from the tested app: no scripts, no
# network, no forms, no framing, even if something slipped through.
_REPORT_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; sandbox"


def _assessment(db: Session, assessment_id: str) -> tuple[Assessment, Product]:
    a = db.get(Assessment, assessment_id)
    p = db.get(Product, a.product_id) if a else None
    if a is None or p is None:  # one shared workspace
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    return a, p


@router.post("/assessments/{assessment_id}/finish", response_model=ProductOut)
def finish(assessment_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    """Stop running checks, start nothing more, and build the report now."""
    a, p = _assessment(db, assessment_id)
    try:
        report = reports.finish(db, p, a, user.id)
    except reports.ReportRequestError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit.record(db, user.id, "assessment.finish", "assessment", a.id, {"reportId": report.id}, request)
    return to_out(db, p)


@router.get("/assessments/{assessment_id}/report", response_model=ReportOut | None)
def assessment_report(assessment_id: str, db: Session = Depends(get_db), _: User = Depends(current_user)) -> dict[str, Any] | None:
    a, _product = _assessment(db, assessment_id)
    return assessments.report_of(db, a)


@router.post("/assessments/{assessment_id}/report", response_model=ProductOut)
def rebuild(assessment_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    a, p = _assessment(db, assessment_id)
    try:
        report = reports.rebuild(db, p, a, user.id)
    except reports.ReportRequestError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit.record(db, user.id, "report.rebuild", "assessment", a.id, {"reportId": report.id}, request)
    return to_out(db, p)


class WorkflowIn(Camel):
    steps: list[dict[str, Any]]


def _save_workflow(db: Session, a: Assessment, p: Product, steps: list[dict[str, Any]] | None, user: User, request: Request) -> ProductOut:
    if reports.is_stopped(db, a.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "This assessment is finished.")
    if steps is not None:
        ran = set(db.scalars(select(TestRun.capability).where(TestRun.assessment_id == a.id)))
        try:
            steps = workflows.validate(steps, list(a.checks), ran)
        except workflows.WorkflowError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    a.workflow = steps
    db.commit()
    audit.record(db, user.id, "assessment.workflow", "assessment", a.id, {"steps": [s["capability"] for s in workflows.steps_of(a) if s["enabled"]]}, request)
    autorun_safely(db, p.id, user.id)  # the next step may start, or the report may now be due
    return to_out(db, p)


@router.put("/assessments/{assessment_id}/workflow", response_model=ProductOut)
def save_workflow(assessment_id: str, body: WorkflowIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    """Change the order of the checks, turn some off, add conditions. Steps that already ran stay on."""
    a, p = _assessment(db, assessment_id)
    return _save_workflow(db, a, p, body.steps, user, request)


@router.delete("/assessments/{assessment_id}/workflow", response_model=ProductOut)
def reset_workflow(assessment_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    """Back to the default order, everything on."""
    a, p = _assessment(db, assessment_id)
    return _save_workflow(db, a, p, None, user, request)


@router.get("/assessments/{assessment_id}/events")
def events(assessment_id: str, db: Session = Depends(get_db), _: User = Depends(current_user)) -> StreamingResponse:
    """Live Execution: real events for one assessment (Server-Sent Events). Ends when it's done."""
    _assessment(db, assessment_id)
    return StreamingResponse(execution.stream(assessment_id), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/reports/{report_id}/{kind}")
def download(report_id: str, kind: Literal["html", "pdf", "csv"], download_file: bool = Query(False, alias="download"), db: Session = Depends(get_db), _: User = Depends(current_user)) -> Response:
    report = db.get(Report, report_id)
    if report is None or report.status != "done":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    if kind == "csv":
        content = reports.build_csv(db, report)
        disp = "attachment" if download_file else "inline"
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Content-Disposition": f'{disp}; filename="agnoguard-report-v{report.version}.csv"',
        }
        return Response(content=content, media_type="text/csv; charset=utf-8", headers=headers)
    path = reports.file_path(report, kind)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    media = "text/html; charset=utf-8" if kind == "html" else "application/pdf"
    headers = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": _REPORT_CSP, "Cache-Control": "no-store"}
    return FileResponse(path, media_type=media, filename=f"agnoguard-report-v{report.version}.{kind}", content_disposition_type="attachment" if download_file else "inline", headers=headers)
