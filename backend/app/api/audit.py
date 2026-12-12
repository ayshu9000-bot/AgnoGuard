"""The audit log page: who did what, searchable and exportable. Admins only; secrets are never shown."""

import csv
import io
import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, not_, or_, select
from sqlalchemy.orm import Session

from .. import audit
from ..config import settings
from ..db import get_db
from ..models import AuditLog, Product, User as UserRow
from ..security import User, require_admin
from ..testing.redact import redact

router = APIRouter(tags=["audit"])

_ESC = "\\"
_CSV_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _like(text: str) -> str:
    """Text as a LIKE pattern that matches it literally."""
    return text.replace(_ESC, _ESC * 2).replace("%", _ESC + "%").replace("_", _ESC + "_")


def _parse_time(value: str | None, name: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"'{name}' must be a date and time like 2026-12-01T10:00:00Z.") from exc


def _filters(q: str | None, category: str | None, source: str | None, since: str | None, until: str | None) -> list[Any]:
    where: list[Any] = []
    person = AuditLog.actor.like(_like("usr_") + "%", escape=_ESC)
    if q and q.strip():
        pattern = f"%{_like(q.strip())}%"
        where.append(or_(*(col.ilike(pattern, escape=_ESC) for col in (AuditLog.action, AuditLog.target_id, AuditLog.actor, UserRow.name, UserRow.email))))
    if category:
        where.append(AuditLog.action.like(f"{_like(category)}.%", escape=_ESC))
    if source == "user":
        where.append(person)
    elif source == "system":
        where.append(not_(person))
    elif source not in (None, "", "all"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "'source' must be user, system or all.")
    if (start := _parse_time(since, "since")) is not None:
        where.append(AuditLog.ts >= start)
    if (end := _parse_time(until, "until")) is not None:
        where.append(AuditLog.ts <= end)
    return where


def _safe(value: Any) -> Any:
    """Details as stored, with secrets removed from every text in them."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: _safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_safe(v) for v in value]
    return value


def _entries(where: list[Any]):
    """Entries joined with the person who did them (system entries have no person)."""
    return select(AuditLog, UserRow).outerjoin(UserRow, UserRow.id == AuditLog.actor).where(*where)


def _target_labels(db: Session, rows: list[tuple[AuditLog, UserRow | None]]) -> dict[tuple[str, str], str]:
    """Readable names for the products and users that entries point at."""
    labels: dict[tuple[str, str], str] = {}
    product_ids = {e.target_id for e, _ in rows if e.target_type == "product" and e.target_id}
    if product_ids:
        for pid, name in db.execute(select(Product.id, Product.name).where(Product.id.in_(product_ids))):
            labels[("product", pid)] = name
    user_ids = {e.target_id for e, _ in rows if e.target_type == "user" and e.target_id}
    if user_ids:
        for uid, name in db.execute(select(UserRow.id, UserRow.name).where(UserRow.id.in_(user_ids))):
            labels[("user", uid)] = name
    return labels


def _item(entry: AuditLog, actor: UserRow | None, labels: dict[tuple[str, str], str]) -> dict[str, Any]:
    is_person = entry.actor.startswith("usr_")
    return {
        "id": entry.id,
        "ts": entry.ts.isoformat() if entry.ts else None,
        "actor": {
            "id": entry.actor,
            "name": actor.name if actor else ("Deleted user" if is_person else entry.actor.replace("-", " ").replace("_", " ").title()),
            "email": actor.email if actor else None,
            "kind": "user" if is_person else "system",
        },
        "action": entry.action,
        "category": entry.action.split(".", 1)[0],
        "target": {"type": entry.target_type, "id": entry.target_id, "label": labels.get((entry.target_type or "", entry.target_id or ""))},
        "details": _safe(entry.detail) if entry.detail else None,
    }


@router.get("/audit")
def list_audit(
    q: str | None = Query(None, max_length=200),
    category: str | None = Query(None, max_length=64),
    source: str | None = Query(None, max_length=10),
    since: str | None = Query(None, max_length=40),
    until: str | None = Query(None, max_length=40),
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> dict[str, Any]:
    where = _filters(q, category, source, since, until)
    total = db.scalar(select(func.count()).select_from(AuditLog).outerjoin(UserRow, UserRow.id == AuditLog.actor).where(*where)) or 0
    rows = db.execute(_entries(where).order_by(AuditLog.ts.desc(), AuditLog.id.desc()).limit(limit).offset(offset)).all()
    labels = _target_labels(db, rows)
    # The category choices come from what is really recorded, so the filter never offers an empty one.
    categories = sorted({a.split(".", 1)[0] for a in db.scalars(select(AuditLog.action).distinct())})
    return {"items": [_item(e, u, labels) for e, u in rows], "total": total, "categories": categories, "limit": limit, "offset": offset}


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_CSV_FORMULA_START) else text  # a spreadsheet must not run an entry as a formula


@router.get("/audit/verify")
def verify_audit(db: Session = Depends(get_db), _: User = Depends(require_admin)) -> dict[str, Any]:
    """Checks that no entry was changed, removed or reordered since it was written."""
    return audit.verify(db)


@router.get("/audit/export")
def export_audit(
    request: Request,
    q: str | None = Query(None, max_length=200),
    category: str | None = Query(None, max_length=64),
    source: str | None = Query(None, max_length=10),
    since: str | None = Query(None, max_length=40),
    until: str | None = Query(None, max_length=40),
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
) -> Response:
    where = _filters(q, category, source, since, until)
    rows = db.execute(_entries(where).order_by(AuditLog.ts.desc(), AuditLog.id.desc()).limit(settings.audit_export_max_rows)).all()
    labels = _target_labels(db, rows)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["When (UTC)", "Source", "Who", "Email", "Action", "Target type", "Target", "Target name", "Details"])
    for entry, actor in rows:
        item = _item(entry, actor, labels)
        writer.writerow(
            [
                _cell(v)
                for v in (
                    item["ts"], item["actor"]["kind"], item["actor"]["name"], item["actor"]["email"], item["action"],
                    item["target"]["type"], item["target"]["id"], item["target"]["label"],
                    json.dumps(item["details"], ensure_ascii=False) if item["details"] else "",
                )
            ]
        )
    audit.record(db, user.id, "audit.export", "audit", None, {"rows": len(rows), "category": category, "source": source}, request)
    return Response(out.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="agnoguard-audit-log.csv"'})
