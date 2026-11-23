from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from .. import audit, reports
from ..db import get_db
from ..models import Assessment, Product, Report
from ..schemas import ProductOut
from ..security import User, current_user
from .products import to_out

router = APIRouter(tags=["reports"])

# The report is our own escaped HTML, but it quotes text from the tested app: no scripts, no
# network, no forms, no framing, even if something slipped through.
_REPORT_CSP = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; sandbox"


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


@router.post("/assessments/{assessment_id}/report", response_model=ProductOut)
def rebuild(assessment_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProductOut:
    a, p = _assessment(db, assessment_id)
    try:
        report = reports.rebuild(db, p, a, user.id)
    except reports.ReportRequestError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit.record(db, user.id, "report.rebuild", "assessment", a.id, {"reportId": report.id}, request)
    return to_out(db, p)


@router.get("/reports/{report_id}/{kind}")
def download(report_id: str, kind: Literal["html", "pdf"], db: Session = Depends(get_db), _: User = Depends(current_user)) -> FileResponse:
    report = db.get(Report, report_id)
    path = reports.file_path(report, kind) if report and report.status == "done" else None
    if report is None or path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    media = "text/html; charset=utf-8" if kind == "html" else "application/pdf"
    headers = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": _REPORT_CSP, "Cache-Control": "no-store"}
    return FileResponse(path, media_type=media, filename=f"agnoguard-report-v{report.version}.{kind}", content_disposition_type="inline", headers=headers)
