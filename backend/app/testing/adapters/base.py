"""Common adapter contract. Every testing tool plugs in through this interface."""

import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

ResultStatus = Literal["passed", "failed", "error", "blocked", "unsupported", "inconclusive", "skipped"]
OutcomeStatus = Literal["completed", "error", "blocked", "cancelled"]


@dataclass
class ResultData:
    name: str
    status: ResultStatus
    severity: str | None = None
    code: str | None = None
    description: str | None = None
    expected: str | None = None
    actual: str | None = None
    reproduction: str | None = None
    evidence: list[str] = field(default_factory=list)
    screenshot: str | None = None
    error: str | None = None
    duration_ms: int | None = None


@dataclass
class AdapterOutcome:
    status: OutcomeStatus
    tool: str
    tool_version: str
    detail: str | None = None
    results: list[ResultData] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] | None = None
    artifacts: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class RunContext:
    run_id: str
    target_url: str
    options: dict[str, Any]
    work_dir: Path
    product_root: Path | None
    discovery: dict[str, Any]
    should_cancel: Callable[[], bool]
    # HTTP headers sent with every test request (the product's "test" settings, e.g. Authorization).
    headers: dict[str, str] = field(default_factory=dict)
    # The product's secret values: removed from everything stored as evidence.
    secrets: list[str] = field(default_factory=list)
    product_id: str = ""
    # "sandbox" when the target is the product built and run by AgnoGuard, "live" for an authorised Live URL.
    target_kind: str = "live"
    # Sandbox runs: the container whose network a browser joins, and the app's URL inside it.
    sandbox_network: str | None = None
    sandbox_inner_url: str | None = None
    # Shows what the run is doing right now (e.g. "Downloading the browser").
    progress: Callable[[str], None] = lambda _detail: None


class Adapter(Protocol):
    capability: str
    tool: str

    def version(self) -> str: ...

    def run(self, ctx: RunContext) -> AdapterOutcome: ...


# ── Running tool processes safely ────────────────────────────────────────────
_ENV_KEEP = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "PATH", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA")


def tool_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Minimal environment for tool processes. Secrets (API keys etc.) are never passed through."""
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "NO_COLOR": "1"})
    if extra:
        env.update(extra)
    return env


def venv_executable(name: str) -> str:
    """Path to a console script installed in our own virtualenv (never from PATH)."""
    scripts = Path(sys.executable).parent
    for candidate in (scripts / f"{name}.exe", scripts / name):
        if candidate.exists():
            return str(candidate)
    raise FileNotFoundError(f"{name} is not installed")


@dataclass
class ProcessResult:
    exit_code: int | None
    timed_out: bool
    cancelled: bool
    seconds: float


def run_process(
    cmd: list[str],
    cwd: Path,
    log_path: Path,
    timeout_s: float,
    should_cancel: Callable[[], bool],
    env: dict[str, str] | None = None,
) -> ProcessResult:
    """Run a fixed argument list (no shell). Stops on timeout or cancellation."""
    start = time.monotonic()
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env or tool_env(), creationflags=flags)
        timed_out = cancelled = False
        last_check = 0.0
        while proc.poll() is None:
            now = time.monotonic()
            if now - start > timeout_s:
                timed_out = True
            elif now - last_check > 1.0:
                last_check = now
                cancelled = should_cancel()
            if timed_out or cancelled:
                proc.kill()
                proc.wait(timeout=10)
                break
            time.sleep(0.2)
    return ProcessResult(proc.returncode if not (timed_out or cancelled) else None, timed_out, cancelled, time.monotonic() - start)
