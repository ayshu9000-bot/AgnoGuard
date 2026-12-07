"""Keeping AgnoGuard running on this PC: a daily database backup, the last few kept.

Called every 30 s by the sandbox reaper loop; it does real work at most once a day. Only
PostgreSQL is backed up (the SQLite file is already a plain file). It deletes only its own old
backups (`agnoguard-*.dump` in data/backups), never anything else.
"""

import logging
import threading
import time
from pathlib import Path

from . import audit
from .config import settings
from .db import SessionLocal

log = logging.getLogger("agnoguard.maintenance")

KEEP = 7  # backups kept
EVERY_S = 24 * 3600  # a new backup when the newest is older than this
RETRY_S = 3600  # after a failed backup, wait this long before trying again

_lock = threading.Lock()
_running = False
_last_attempt = 0.0


def backups_dir() -> Path:
    return settings.data_dir / "backups"


def _files(folder: Path) -> list[Path]:
    return sorted(folder.glob("agnoguard-*.dump"), key=lambda p: p.stat().st_mtime) if folder.exists() else []


def newest_age_s(folder: Path | None = None) -> float | None:
    files = _files(folder or backups_dir())
    return time.time() - files[-1].stat().st_mtime if files else None


def prune(folder: Path | None = None, keep: int = KEEP) -> int:
    """Delete the oldest backups beyond `keep`. Returns how many were removed."""
    files = _files(folder or backups_dir())
    old = files[:-keep] if keep > 0 else files
    for f in old:
        f.unlink(missing_ok=True)
    return len(old)


def _audit(action: str, detail: dict) -> None:
    """The audit log is a record, never a reason for a backup to fail."""
    try:
        with SessionLocal() as db:
            audit.record(db, "system", action, "database", None, detail)
    except Exception:
        log.warning("Couldn't write %s to the audit log", action, exc_info=True)


def _do_backup() -> None:
    global _running
    from .pgsetup import BackupError, make_backup

    try:
        path = make_backup(backups_dir())
        removed = prune()
        _audit("backup.made", {"file": path.name, "bytes": path.stat().st_size, "removed": removed})
        log.info("Database backup written: %s", path.name)
    except BackupError as exc:
        log.warning("Database backup failed: %s", exc)
        _audit("backup.failed", {"error": str(exc)[:200]})
    except Exception:
        log.exception("Database backup crashed")
    finally:
        with _lock:
            _running = False


def tick() -> bool:
    """Start a backup in the background if one is due. Returns True when it started one."""
    global _running, _last_attempt
    if not settings.uses_postgres:
        return False
    with _lock:
        age = newest_age_s()
        due = age is None or age > EVERY_S
        if _running or not due or time.time() - _last_attempt < RETRY_S:
            return False
        _running, _last_attempt = True, time.time()
    threading.Thread(target=_do_backup, name="agnoguard-backup", daemon=True).start()
    return True
