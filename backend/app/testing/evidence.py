"""Evidence storage: raw tool reports and logs kept per test run.

Files live in data/evidence/<run id>/. Each stored artifact is recorded with its
size and SHA-256 so reports can reference exactly what was collected.
"""

import hashlib
import re
import shutil
from pathlib import Path
from typing import Any

from ..config import settings
from .redact import redact

_RUN_ID = re.compile(r"^run_[0-9a-f]{12}$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
MAX_ARTIFACT_BYTES = 50 * 1024 * 1024


def evidence_root() -> Path:
    return settings.data_dir / "evidence"


def run_dir(run_id: str) -> Path:
    if not _RUN_ID.match(run_id):
        raise ValueError("Invalid run id")
    path = evidence_root() / run_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def artifact_path(run_id: str, name: str) -> Path | None:
    """Resolve a stored artifact safely (no traversal). Returns None if missing."""
    if not _NAME.match(name):
        return None
    base = run_dir(run_id).resolve()
    path = (base / name).resolve()
    if path.parent != base or not path.is_file():
        return None
    return path


def describe(path: Path, kind: str, label: str) -> dict[str, Any]:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"name": path.name, "kind": kind, "label": label, "bytes": path.stat().st_size, "sha256": digest.hexdigest()}


def _remove(text: str, secrets: list[str] | None) -> str:
    for s in sorted(secrets or [], key=len, reverse=True):
        if len(s) >= 4:
            text = text.replace(s, "[REDACTED]")
    return text


def store_file(run_id: str, src: Path, name: str, kind: str, label: str, sanitize: bool = True, secrets: list[str] | None = None) -> dict[str, Any] | None:
    """Copy a tool output into the run's evidence folder (text is redacted). Oversized files are skipped."""
    if not src.is_file() or src.stat().st_size > MAX_ARTIFACT_BYTES:
        return None
    dest = run_dir(run_id) / name
    if sanitize:
        text = _remove(src.read_text(encoding="utf-8", errors="replace"), secrets)
        dest.write_text(redact(text, limit=MAX_ARTIFACT_BYTES) or "", encoding="utf-8")
    else:
        shutil.copyfile(src, dest)
    return describe(dest, kind, label)


def store_text(run_id: str, name: str, text: str, kind: str, label: str, secrets: list[str] | None = None) -> dict[str, Any]:
    dest = run_dir(run_id) / name
    dest.write_text(redact(_remove(text, secrets), limit=2 * 1024 * 1024) or "", encoding="utf-8")
    return describe(dest, kind, label)


def remove_run(run_id: str) -> None:
    path = evidence_root() / run_id
    if _RUN_ID.match(run_id) and path.exists():
        shutil.rmtree(path, ignore_errors=True)
