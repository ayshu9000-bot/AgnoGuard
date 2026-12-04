"""The pre-flight report: what AgnoGuard found in an upload, shown to the owner before any testing starts.

Reads the extracted files only; nothing is executed. Secret files are found by NAME, never by reading
their contents, and the report says so. What counts as junk or a secret file comes from `.env`.
"""

import fnmatch
import os
from pathlib import Path
from typing import Any

from ..config import settings

MAX_LISTED = 50  # names shown per list; the totals are always exact up to the file limit


def _stats(folder: Path, budget: int) -> tuple[int, int]:
    """Files and bytes under a skipped folder, reading at most `budget` entries."""
    files = size = 0
    for dirpath, _dirs, names in os.walk(folder):
        for name in names:
            files += 1
            if files > budget:
                return files, size
            try:
                size += (Path(dirpath) / name).stat().st_size
            except OSError:
                pass
    return files, size


def _is_secret_file(name: str) -> bool:
    lowered = name.lower()
    if any(fnmatch.fnmatch(lowered, p.lower()) for p in settings.secret_file_ignore):
        return False
    return any(fnmatch.fnmatch(lowered, p.lower()) for p in settings.secret_file_patterns)


def build(root: Path, discovery: dict[str, Any], confirmed: bool) -> dict[str, Any]:
    """The report for the extracted source at `root`, given what discovery found."""
    skip = {d.lower() for d in settings.exclude_dirs}
    skipped: list[dict[str, Any]] = []
    secrets: list[str] = []
    secret_total = 0
    budget = settings.max_files
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        keep = []
        for d in dirnames:
            if d.lower() in skip:
                files, size = _stats(here / d, budget)
                skipped.append({"path": (here / d).relative_to(root).as_posix(), "files": files, "megabytes": round(size / (1024 * 1024), 1)})
            else:
                keep.append(d)
        dirnames[:] = keep
        for name in filenames:
            if _is_secret_file(name):
                secret_total += 1
                if len(secrets) < MAX_LISTED:
                    secrets.append((here / name).relative_to(root).as_posix())
    skipped.sort(key=lambda s: s["megabytes"], reverse=True)
    return {
        "frameworks": list(discovery.get("frameworks") or []),
        "languages": [lang["name"] for lang in discovery.get("languages") or []],
        "entryPoints": [s.get("command") for s in discovery.get("startCommands") or [] if s.get("command")],
        "containerFiles": list(discovery.get("containerFiles") or []),
        "hybrid": discovery.get("hybrid"),
        "skipped": skipped[:MAX_LISTED],
        "skippedTotal": len(skipped),
        "secretFiles": secrets,
        "secretFilesTotal": secret_total,
        "secretsChecked": "by file name only: contents were not read",
        "confirmed": confirmed,
    }


def awaiting_confirmation(discovery: dict[str, Any] | None) -> bool:
    """True when the report exists and the owner has not confirmed it yet (older products have none)."""
    report = (discovery or {}).get("preflight")
    return bool(report) and report.get("confirmed") is False
