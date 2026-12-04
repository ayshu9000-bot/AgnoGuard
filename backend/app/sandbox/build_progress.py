"""Makes a Docker build log readable: which step it is on, and the log without the noise.

BuildKit's plain log prints every download tick and every npm warning. This reads that log (it never
changes the stored file) to show the current step in words and to fold the repetitive lines away.
What a step is called comes from build_labels.json, so adding a label is a data change.
"""

import json
import re
from pathlib import Path
from typing import Any

_LABELS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(item["pattern"], re.I), item["label"])
    for item in json.loads((Path(__file__).with_name("build_labels.json")).read_text(encoding="utf-8"))
]
_STEP = re.compile(r"^#(\d+) \[(\d+)/(\d+)\] (.+)$")
# Lines that repeat or only report progress: shown as a count instead.
_NOISE: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("download progress", re.compile(r"^#\d+ (sha256:[0-9a-f]{12,} [\d.]+\s?[kKMG]?B / [\d.]+\s?[kKMG]?B|extracting sha256:)")),
    ("package warnings", re.compile(r"^#\d+ [\d.]+ npm (warn|notice)\b", re.I)),
)


def label_for(title: str) -> str | None:
    """A plain name for a build step, e.g. 'RUN npm ci' -> 'Installing packages'."""
    return next((label for pattern, label in _LABELS if pattern.search(title)), None)


def current_step(log: str) -> dict[str, Any] | None:
    """The latest numbered step in the log: {index, total, title, label}."""
    found = None
    for line in log.splitlines():
        if m := _STEP.match(line):
            found = {"index": int(m.group(2)), "total": int(m.group(3)), "title": m.group(4)[:200], "label": label_for(m.group(4))}
    return found


def tidy(log: str) -> tuple[str, dict[str, int]]:
    """The log without progress ticks and package warnings, and how many lines of each kind were folded."""
    kept: list[str] = []
    hidden: dict[str, int] = {}
    for line in log.splitlines():
        kind = next((name for name, pattern in _NOISE if pattern.match(line)), None)
        if kind:
            hidden[kind] = hidden.get(kind, 0) + 1
        else:
            kept.append(line)
    return "\n".join(kept), hidden
