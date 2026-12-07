"""The facts the assistant must use to describe a product's testing: the same answer the product page shows,
what each check really covered, and the verdict with its reasons. Built from stored data only, so the assistant
cannot say "the UI check finished successfully" about a run that opened one screen, or blame a missing API file
for a verdict that has other reasons."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import assessments, guidance, reports
from .models import Product, TestRun


def _run_fact(run: TestRun) -> dict[str, Any]:
    summary = run.summary if isinstance(run.summary, dict) else {}
    cov = summary.get("coverage") if isinstance(summary.get("coverage"), dict) else None
    fact: dict[str, Any] = {
        "check": run.capability,
        "runStatus": run.status,  # the tool's own state: "completed" only means the tool finished
        "outcome": summary.get("outcomeLabel") if run.status == "completed" else None,  # Passed, Failed, Inconclusive or Partially tested
        "detail": run.status_detail,
        "runId": run.id,
    }
    if cov:
        fact["coverage"] = {
            "screensOpened": cov.get("openedText"),
            "notTested": [g.get("text") for g in cov.get("gaps") or []],
            "notes": cov.get("notes") or [],
            "guidedTests": cov.get("journeys"),
        }
    state = {"error": "failed", "blocked": "blocked", "cancelled": "cancelled", "needs-input": "needs-input"}.get(run.status)
    g = guidance.explain(run.capability, state, None, run) if state else None
    if g:
        fact["whatHappened"] = {"what": g["what"], "why": g["why"], "fix": g["fix"]}
    return fact


def plain_facts(db: Session, product: Product) -> dict[str, Any]:
    """answer, readiness, verdict (with its reasons) and what each latest run really covered."""
    assessment = assessments.latest(db, product.id)
    out: dict[str, Any] = {"answer": None, "readiness": [], "verdict": None, "latestRuns": []}
    if assessment is not None:
        info = assessments.describe(db, product, assessment)
        out["answer"] = info.get("answer")
        out["readiness"] = info.get("readiness") or []
        report = reports.latest(db, assessment.id)
        out["verdict"] = {"value": assessment.verdict, "reasons": list((report.data or {}).get("reasons") or []) if report is not None else []}
    latest: dict[str, TestRun] = {}
    for run in db.scalars(select(TestRun).where(TestRun.product_id == product.id).order_by(TestRun.created_at.desc()).limit(30)):
        latest.setdefault(run.capability, run)
    out["latestRuns"] = [_run_fact(run) for run in latest.values()]
    return out
