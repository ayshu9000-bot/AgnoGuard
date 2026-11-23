"""Daily database backup: due only when the newest is old, retried slowly after a failure, and
only its own old files are ever deleted."""

import os
import time
from pathlib import Path

from app import maintenance
from app.config import settings


def _dump(folder: Path, name: str, age_s: float) -> Path:
    path = folder / name
    path.write_bytes(b"x")
    t = time.time() - age_s
    os.utime(path, (t, t))
    return path


def test_prune_keeps_the_newest_and_touches_nothing_else(tmp_path: Path):
    for i in range(10):
        _dump(tmp_path, f"agnoguard-2026112{i}.dump", age_s=(10 - i) * 3600)
    other = tmp_path / "notes.txt"
    other.write_text("keep me")
    manual = tmp_path / "my-own-copy.dump"
    manual.write_bytes(b"x")
    assert maintenance.prune(tmp_path, keep=7) == 3
    left = sorted(p.name for p in tmp_path.glob("agnoguard-*.dump"))
    assert left == [f"agnoguard-2026112{i}.dump" for i in range(3, 10)]  # the 7 newest
    assert other.exists() and manual.exists()  # not ours: never deleted


def test_age_of_the_newest_backup(tmp_path: Path):
    assert maintenance.newest_age_s(tmp_path) is None
    _dump(tmp_path, "agnoguard-a.dump", age_s=7200)
    _dump(tmp_path, "agnoguard-b.dump", age_s=60)
    assert 55 < maintenance.newest_age_s(tmp_path) < 120


def test_tick_does_nothing_without_postgres(monkeypatch):
    monkeypatch.setattr(type(settings), "uses_postgres", property(lambda self: False))
    assert maintenance.tick() is False


def test_tick_backs_up_when_due_and_retries_slowly(monkeypatch, tmp_path: Path):
    started = []
    monkeypatch.setattr(type(settings), "uses_postgres", property(lambda self: True))
    monkeypatch.setattr(maintenance, "backups_dir", lambda: tmp_path)
    monkeypatch.setattr(maintenance.threading, "Thread", lambda target, **kw: type("T", (), {"start": lambda self: started.append(target)})())
    monkeypatch.setattr(maintenance, "_running", False)
    monkeypatch.setattr(maintenance, "_last_attempt", 0.0)

    assert maintenance.tick() is True and len(started) == 1  # none yet: due
    maintenance._running = False
    assert maintenance.tick() is False  # just tried: wait before the next attempt
    maintenance._last_attempt = time.time() - maintenance.RETRY_S - 1
    _dump(tmp_path, "agnoguard-fresh.dump", age_s=60)
    assert maintenance.tick() is False  # a recent backup exists: not due
    for f in tmp_path.glob("*.dump"):
        os.utime(f, (time.time() - maintenance.EVERY_S - 10,) * 2)
    assert maintenance.tick() is True  # the newest is over a day old
    maintenance._running = False


def test_failed_backup_is_reported_not_raised(client, monkeypatch, tmp_path: Path):
    from sqlalchemy import select

    from app import pgsetup
    from app.db import SessionLocal
    from app.models import AuditLog

    monkeypatch.setattr(maintenance, "backups_dir", lambda: tmp_path)

    def boom(folder=None):
        raise pgsetup.BackupError("Docker is needed: Docker not running")

    monkeypatch.setattr(pgsetup, "make_backup", boom)
    maintenance._running = True
    maintenance._do_backup()  # must not raise
    assert maintenance._running is False
    assert list(tmp_path.iterdir()) == []
    with SessionLocal() as db:  # and the failure is on record
        row = db.scalars(select(AuditLog).where(AuditLog.action == "backup.failed")).first()
    assert row is not None and "Docker not running" in row.detail["error"]


def test_audit_problems_never_break_a_backup(monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("database gone")

    monkeypatch.setattr(maintenance, "SessionLocal", broken)
    maintenance._audit("backup.made", {})  # logged, not raised
