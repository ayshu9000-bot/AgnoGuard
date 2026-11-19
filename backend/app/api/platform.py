import shutil

from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .. import ai_settings, assessments
from ..config import settings
from ..db import get_db
from ..jobs import runner
from ..models import Assessment, Product, utcnow
from ..sandbox import docker
from ..schemas import ComponentStatus, CurrentUserOut, ListResponse
from ..security import User, current_user

router = APIRouter(tags=["platform"])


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
    return ListResponse(items=items)


@router.get("/assessments")
def list_assessments(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    rows = db.execute(
        select(Assessment, Product)
        .join(Product, Product.id == Assessment.product_id)
        .where(Assessment.owner_id == user.id)
        .order_by(Assessment.created_at.desc())
        .limit(50)
    ).all()
    items = [assessments.overview_row(db, p, a) for a, p in rows]
    return {"items": items, "total": len(items)}


# Agents and findings arrive in later phases. Until then these return real, empty lists.


@router.get("/agents")
def list_agents(_: User = Depends(current_user)) -> dict:
    return {"items": [], "total": 0}


@router.get("/findings")
def list_findings(_: User = Depends(current_user)) -> dict:
    return {"items": [], "total": 0}
