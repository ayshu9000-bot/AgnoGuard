"""The audit log. Every entry is chained to the one before it, so editing, removing or
reordering entries in the database shows up in `verify`.

With a passport signing key configured the chain is keyed (HMAC), so it can't be rebuilt by
someone who only has the database. Nothing kept inside the database can show that it was
rolled back to an older copy, or reset to look as if chaining had just started: compare the
head hash and the entry counts with a copy kept elsewhere if that matters.
"""

import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any

from fastapi import Request
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from .models import AuditHead, AuditLog

_START = "0" * 64


def _key(key_id: str | None = None) -> tuple[str | None, bytes | None]:
    """(key id, key) from the passport key ring, or (None, None) when none is configured."""
    from .governance.passport import PassportSigningError, _signing_keyring

    try:
        keys, active = _signing_keyring()
    except PassportSigningError:
        return None, None
    wanted = key_id or active
    return (wanted, keys[wanted]) if wanted in keys else (wanted, None)


def _canonical(entry: AuditLog) -> bytes:
    ts = entry.ts.astimezone(UTC).replace(tzinfo=None) if entry.ts.tzinfo else entry.ts
    body = {
        "seq": entry.seq, "prev": entry.prev_hash, "ts": ts.isoformat(), "actor": entry.actor, "action": entry.action,
        "targetType": entry.target_type, "targetId": entry.target_id, "detail": entry.detail,
        "clientIp": entry.client_ip, "keyId": entry.key_id,
    }  # fmt: skip
    return json.dumps(json.loads(json.dumps(body)), sort_keys=True, separators=(",", ":")).encode()


def _digest(entry: AuditLog, key: bytes | None) -> str:
    data = _canonical(entry)
    return hmac.new(key, data, hashlib.sha256).hexdigest() if key else hashlib.sha256(data).hexdigest()


def _next_link(db: Session) -> AuditHead:
    # The UPDATE comes first: it takes the row (PostgreSQL) or database (SQLite) write lock,
    # so two writers can't both chain onto the same entry.
    taken = db.execute(update(AuditHead).where(AuditHead.id == 1).values(seq=AuditHead.seq + 1))
    if taken.rowcount == 0:
        db.execute(insert(AuditHead).values(id=1, seq=1, entry_hash=_START))
    return db.scalars(select(AuditHead).where(AuditHead.id == 1).execution_options(populate_existing=True)).one()


def record(
    db: Session,
    actor: str,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    detail: dict[str, Any] | None = None,
    request: Request | None = None,
    commit: bool = True,
) -> None:
    """Append an audit entry. Never put secrets in `detail`."""
    db.flush()
    head = _next_link(db)
    key_id, key = _key()
    entry = AuditLog(
        ts=datetime.now(UTC),
        actor=actor,
        action=action,
        target_type=target_type,
        target_id=target_id,
        detail=detail,
        client_ip=request.client.host if request and request.client else None,
        seq=head.seq,
        prev_hash=head.entry_hash,
        key_id=key_id if key else None,
    )
    entry.entry_hash = _digest(entry, key)
    head.entry_hash = entry.entry_hash
    db.add(entry)
    db.flush()
    if commit:
        db.commit()


def verify(db: Session) -> dict[str, Any]:
    """Walk the whole chain. Entries written before chaining existed are counted, not checked."""
    head = db.get(AuditHead, 1, populate_existing=True)
    previous, seq, checked, unchained, unsigned, signed_seen = _START, 0, 0, 0, 0, False

    def result(problem: str | None = None) -> dict[str, Any]:
        return {"intact": problem is None, "problem": problem, "checked": checked, "unsigned": unsigned,
                "beforeChaining": unchained, "headHash": previous}  # fmt: skip

    for entry in db.scalars(select(AuditLog).order_by(AuditLog.id).execution_options(populate_existing=True, yield_per=500)):
        if entry.entry_hash is None:
            if checked:
                return result(f"Entry {entry.id} was added without the chain.")
            unchained += 1
            continue
        seq += 1
        if entry.seq != seq or entry.prev_hash != previous:
            return result(f"Entries are missing or out of order before entry {entry.id}.")
        if entry.key_id:
            _, key = _key(entry.key_id)
            if key is None:
                return result(f"The signing key '{entry.key_id}' for entry {entry.id} is not configured.")
            signed_seen = True
        else:
            if signed_seen:
                return result(f"Entry {entry.id} is unsigned but follows signed entries.")
            key = None
            unsigned += 1
        if not hmac.compare_digest(_digest(entry, key), entry.entry_hash):
            return result(f"Entry {entry.id} was changed after it was written.")
        previous = entry.entry_hash
        checked += 1
    if head is None and (checked or unchained):
        return result("The end-of-log record is missing.")
    if unchained and not checked:
        return result("No entry in the log is protected.")
    if head is not None and (head.seq != seq or head.entry_hash != previous):
        return result("Entries were removed from the end of the log.")
    if checked and not signed_seen and _key()[1] is not None:
        return result("A signing key is configured but no entry is signed.")
    return result()
