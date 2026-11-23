import shutil

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import ai_settings
from ..config import settings
from ..db import get_db
from ..jobs import runner
from ..models import utcnow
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


