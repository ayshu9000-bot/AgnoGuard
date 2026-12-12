import shutil
from datetime import UTC

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from .. import agents, ai_settings, assessments, readiness, runtime
from ..agent_platform.registry import AgentRegistry
from ..config import settings
from ..db import get_db
from ..jobs import runner
from ..models import Assessment, Product, TestResult, TestRun, utcnow
from ..sandbox import docker
from ..schemas import ComponentStatus, CurrentUserOut, ListResponse
from ..security import User, current_user

router = APIRouter(tags=["platform"])


@router.get("/health")
def health(db: Session = Depends(get_db)) -> JSONResponse:
    """For start-up scripts and monitors. No sign-in, and nothing but ok / not ok: no names, versions
    or paths. 200 when the database answers and the job runner is alive, else 503."""
    try:
        db.execute(text("SELECT 1"))
        database = True
    except Exception:
        database = False
    ok = database and runner.alive()
    return JSONResponse({"status": "ok" if ok else "down", "database": database, "jobs": runner.alive()}, status_code=200 if ok else 503)


@router.get("/runtime")
def runtime_status(_: User = Depends(current_user)) -> dict:
    """When this backend started, and whether the code on disk changed since (then it must be restarted)."""
    return runtime.status()


@router.get("/me", response_model=CurrentUserOut)
def me(user: User = Depends(current_user)) -> CurrentUserOut:
    return CurrentUserOut(
        id=user.id,
        display_name=user.display_name,
        email=user.email,
        organization_name=user.organization_name,
        roles=user.roles,
    )


@router.get("/platform/status", response_model=ListResponse[ComponentStatus])
def platform_status(db: Session = Depends(get_db), _: User = Depends(current_user)) -> ListResponse[ComponentStatus]:
    now = utcnow()
    items: list[ComponentStatus] = [ComponentStatus(id="api", name="API", health="operational", checked_at=now)]

    try:
        db.execute(text("SELECT 1"))
        items.append(ComponentStatus(id="database", name="Database", health="operational", checked_at=now))
    except Exception:
        items.append(ComponentStatus(id="database", name="Database", health="down", checked_at=now))

    items.append(
        ComponentStatus(
            id="worker",
            name="Job runner",
            health="operational" if runner.alive() else "down",
            checked_at=now,
        )
    )

    free_gb = shutil.disk_usage(settings.data_dir).free / 1024**3
    items.append(
        ComponentStatus(
            id="storage",
            name="Storage",
            health="operational" if free_gb > 5 else "degraded",
            detail=f"{free_gb:.0f} GB free",
            checked_at=now,
        )
    )

    ai = ai_settings.status()
    items.append(
        ComponentStatus(
            id="ai",
            name="AI model",
            health="operational" if ai["verified"] else "degraded" if ai["configured"] else "down",
            detail=None if ai["verified"] else "Key not verified" if ai["configured"] else "Not set",
            checked_at=now,
        )
    )

    available, detail = docker.status()
    items.append(ComponentStatus(id="sandbox", name="Sandbox", health="operational" if available else "down", detail=detail, checked_at=now))

    # Tools for building and testing web and mobile apps. A missing one only limits those apps, so it is "degraded".
    for tool in readiness.check_build_tools():
        items.append(ComponentStatus(id=tool.id, name=tool.name, health="operational" if tool.ok else "degraded", detail=tool.detail, checked_at=now))
    return ListResponse(items=items)


@router.get("/assessments")
def list_assessments(db: Session = Depends(get_db), _: User = Depends(current_user)) -> dict:
    rows = db.execute(
        select(Assessment, Product)
        .join(Product, Product.id == Assessment.product_id)
        .options(selectinload(Product.sandbox))
        .order_by(Assessment.created_at.desc())
        .limit(50)
    ).all()
    assessments.prefetch(db, list({p.id for _, p in rows}), [a.id for a, _ in rows])
    try:
        items = [assessments.overview_row(db, p, a) for a, p in rows]
    finally:
        assessments.release(db)
    return {"items": items, "total": len(items)}


@router.get("/agents")
def list_agents(scope: str = Query("builtin", pattern="^(builtin|all)$"), db: Session = Depends(get_db), _: User = Depends(current_user)) -> dict:
    """The agents AgnoGuard has (built) and the ones planned, with what each is doing now.
    scope=all adds the custom agents created in Agent Studio.
    `runnable` says whether the agent can be started on its own — the same answer GET /agents/{id} gives."""
    items = agents.inventory(db) if scope == "all" else agents.listing(db)
    for item in items:
        item["runnable"] = AgentRegistry.get(item["id"]) is not None
    return {"items": items, "total": len(items), "platforms": list(agents.PLATFORMS)}


_SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


@router.get("/findings")
def list_findings(product_id: str | None = Query(None, alias="productId"), db: Session = Depends(get_db), _: User = Depends(current_user)) -> dict:
    """Open findings: the failed results of each product's latest finished run of each check, with
    the proof the tool gave (what happened, expected, actual, how to reproduce).
    A new run replaces the old one, so a fixed problem stops being listed."""
    query = select(TestRun, Product.name).join(Product, Product.id == TestRun.product_id).where(TestRun.status == "completed").order_by(TestRun.created_at.desc())
    if product_id:
        query = query.where(TestRun.product_id == product_id)
    runs = db.execute(query).all()
    latest: dict[tuple[str, str], tuple[TestRun, str]] = {}
    for run, name in runs:
        latest.setdefault((run.product_id, run.capability), (run, name))
    items = []
    for run, name in latest.values():
        for r in db.scalars(select(TestResult).where(TestResult.run_id == run.id, TestResult.status == "failed")):
            items.append({
                "id": r.id, "title": r.name, "severity": r.severity if r.severity in _SEVERITY_RANK else "medium", "status": "open",
                "productId": run.product_id, "productName": name, "assessmentId": run.assessment_id or "",
                "source": run.tool or run.capability, "runId": run.id, "capability": run.capability, "code": r.code,
                "description": r.description, "expected": r.expected, "actual": r.actual, "reproduction": r.reproduction, "detectedAt": (r.executed_at if r.executed_at.tzinfo else r.executed_at.replace(tzinfo=UTC)).isoformat(),
            })  # fmt: skip
    items.sort(key=lambda f: f["detectedAt"], reverse=True)
    items.sort(key=lambda f: _SEVERITY_RANK[f["severity"]])  # stable: worst first, newest first within a severity
    return {"items": items[:50], "total": len(items)}


@router.get("/platform/intelligence")
def intelligence_status(_: User = Depends(current_user)) -> dict:
    """Exposes AgnoGuard Autonomous Intelligence configuration, open-weight models, and capabilities."""
    from ..intelligence.model_registry import OPEN_WEIGHT_MODELS
    from ..intelligence.token_manager import token_manager
    from ..config import settings

    return {
        "active_provider": settings.ai_provider or "mock",
        "configured_model": settings.ai_model,
        "open_weight_models": OPEN_WEIGHT_MODELS,
        "capabilities": [
            "application_understanding",
            "autonomous_qa_planning",
            "qa_failure_root_cause_analysis",
            "multi_tool_security_correlation",
            "devops_readiness_diagnostics",
            "cross_agent_collaboration_handoffs",
            "remediation_recommendations",
            "adversarial_prompt_injection_defense",
        ],
    }

