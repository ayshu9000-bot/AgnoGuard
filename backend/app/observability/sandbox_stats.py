"""CPU and memory of AgnoGuard's containers, read from `docker stats`.

`docker stats` takes a second or two, so a scrape never waits for it: the scrape gets the last
reading and, when that is old, starts a refresh in the background. None means "not known" (Docker
is not running), which is reported as such instead of as zero usage.
"""

from __future__ import annotations

import json
import re
import threading
import time

_TTL_S = 15.0
_lock = threading.Lock()
_value: list[dict[str, float]] | None = None
_read_at = 0.0
_refreshing = False

_UNITS = {"b": 1, "kb": 10**3, "mb": 10**6, "gb": 10**9, "kib": 2**10, "mib": 2**20, "gib": 2**30}


def parse_bytes(text: str) -> float:
    m = re.match(r"\s*([\d.]+)\s*([a-zA-Z]+)", text)
    return float(m.group(1)) * _UNITS.get(m.group(2).lower(), 0) if m else 0.0


def parse_stats(output: str) -> list[dict[str, float]]:
    rows = []
    for line in output.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not str(row.get("Name", "")).startswith("agnoguard-"):
            continue
        rows.append({"cpu": float(str(row.get("CPUPerc", "0")).rstrip("%") or 0), "memory": parse_bytes(str(row.get("MemUsage", "")).split("/")[0])})
    return rows


def _read() -> list[dict[str, float]] | None:
    from ..sandbox import docker  # noqa: PLC0415

    try:
        done = docker.run(["stats", "--no-stream", "--format", "{{json .}}"], timeout=20)
    except Exception:
        return None
    return parse_stats(done.stdout) if done.returncode == 0 else None


def _refresh() -> None:
    global _value, _read_at, _refreshing
    value = _read()
    with _lock:
        _value, _read_at, _refreshing = value, time.monotonic(), False


def latest() -> list[dict[str, float]] | None:
    global _refreshing
    with _lock:
        stale = time.monotonic() - _read_at > _TTL_S
        if stale and not _refreshing:
            _refreshing = True
            threading.Thread(target=_refresh, name="agnoguard-sandbox-stats", daemon=True).start()
        return _value
