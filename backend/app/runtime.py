"""Has the code changed since this backend started? Python loads the code once, so a fix saved to disk does
nothing until AgnoGuard is restarted. This lets the screen say so, instead of the old code silently running."""

import time
from pathlib import Path

STARTED = time.time()
_APP = Path(__file__).resolve().parent
_cache: tuple[float, float] = (0.0, 0.0)  # (checked at, newest change)


def newest_change() -> float:
    """The newest modification time of the backend's own code and data files (cached for a few seconds)."""
    global _cache
    now = time.time()
    if now - _cache[0] < 5:
        return _cache[1]
    newest = 0.0
    for pattern in ("*.py", "*.json"):
        for p in _APP.rglob(pattern):
            if "__pycache__" not in p.parts:
                try:
                    newest = max(newest, p.stat().st_mtime)
                except OSError:
                    continue
    _cache = (now, newest)
    return newest


def status() -> dict[str, object]:
    changed = newest_change() > STARTED + 2  # a couple of seconds of slack for files written while starting
    return {"startedAt": STARTED, "restartNeeded": changed}
