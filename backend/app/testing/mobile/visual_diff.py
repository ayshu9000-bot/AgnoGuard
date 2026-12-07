"""Lightweight visual regression diffing for AgnoGuard UI screenshots.

Stores per-product baseline PNGs and computes perceptual/scanline drift
without requiring heavy native dependencies.
"""

from __future__ import annotations

import re
import shutil
import struct
import zlib
from pathlib import Path
from typing import Any

from ...config import settings

_SAFE_KEY = re.compile(r"[^a-zA-Z0-9._-]+")


def _png_scanlines(raw: bytes) -> bytes | None:
    """Extract uncompressed IDAT pixel scanlines from a PNG file."""
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    pos = 8
    idat_parts: list[bytes] = []
    while pos + 8 <= len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        data_start = pos + 8
        data_end = data_start + length
        if data_end + 4 > len(raw):
            break
        if ctype == b"IDAT":
            idat_parts.append(raw[data_start:data_end])
        elif ctype == b"IEND":
            break
        pos = data_end + 4
    if not idat_parts:
        return None
    try:
        return zlib.decompress(b"".join(idat_parts))
    except zlib.error:
        return None


def compute_png_drift_percent(baseline_bytes: bytes, current_bytes: bytes) -> float:
    """Return percentage difference (0.0 to 100.0) between two PNG images."""
    if baseline_bytes == current_bytes:
        return 0.0
    a = _png_scanlines(baseline_bytes)
    b = _png_scanlines(current_bytes)
    if a is None or b is None:
        return 100.0
    if a == b:
        return 0.0
    total = max(len(a), len(b), 1)
    min_len = min(len(a), len(b))
    diff_bytes = sum(1 for i in range(min_len) if a[i] != b[i]) + abs(len(a) - len(b))
    return round((diff_bytes / total) * 100.0, 2)


def compare_with_baseline(
    product_id: str,
    screen_key: str,
    screenshot_path: Path,
    threshold_percent: float = 5.0,
) -> dict[str, Any]:
    """Compare `screenshot_path` against stored baseline for `(product_id, screen_key)`."""
    if not product_id or not screenshot_path.is_file():
        return {"status": "skipped", "driftPercent": 0.0}

    safe_prod = _SAFE_KEY.sub("_", product_id)
    safe_key = _SAFE_KEY.sub("_", screen_key)
    baseline_dir = settings.data_dir / "baselines" / safe_prod
    baseline_dir.mkdir(parents=True, exist_ok=True)
    baseline_path = baseline_dir / f"{safe_key}.png"

    if not baseline_path.is_file():
        shutil.copy2(screenshot_path, baseline_path)
        return {
            "status": "baseline_created",
            "driftPercent": 0.0,
            "screenKey": safe_key,
        }

    drift = compute_png_drift_percent(baseline_path.read_bytes(), screenshot_path.read_bytes())
    status = "drift_detected" if drift > threshold_percent else "unchanged"
    return {
        "status": status,
        "driftPercent": drift,
        "screenKey": safe_key,
        "thresholdPercent": threshold_percent,
    }
