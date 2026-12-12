"""Common adapter contract. Every testing tool plugs in through this interface."""

import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx

from ...config import settings
from ...targets import origin
from .. import resources

ResultStatus = Literal["passed", "failed", "error", "blocked", "unsupported", "inconclusive", "skipped"]
OutcomeStatus = Literal["completed", "error", "blocked", "cancelled", "needs-input"]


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
    standard_ref: str | None = None
    validation_status: Literal["verified", "potential", "inconclusive", "blocked", "not_tested"] | None = None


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
    # "needs-input" only: what the app asked for (see testing/needs_input.py). The run waits and is saved.
    pause: dict[str, Any] | None = None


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
    # "github" for a repository link; "zip", "apk", "aab" or "ipa" for an uploaded file.
    source_type: str = ""
    # "sandbox" when the target is the product built and run by AgnoGuard, "live" for an authorised Live URL.
    target_kind: str = "live"
    # Sandbox runs: the container whose network a browser joins, and the app's URL inside it.
    sandbox_network: str | None = None
    sandbox_inner_url: str | None = None
    # The product's test login (product_settings.login_config), or None. Never written to evidence.
    login: dict[str, str] | None = None
    # Why a configured login was not used (e.g. production target without approval).
    login_note: str | None = None
    # Continuing a run that stopped for the owner: the saved state is put back into the browser, and what
    # the owner typed (e.g. password, one-time code) is passed in values. skip_walls = stop asking, record walls as before.
    resuming: bool = False
    input_values: dict[str, str] = field(default_factory=dict)
    skip_walls: bool = False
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
    out_of_memory: bool = False


def kill_tree(proc: subprocess.Popen) -> None:
    """Kill a process and its children. On Windows, killing a .bat wrapper or emulator.exe alone
    leaves the real program (java, qemu) running."""
    if os.name == "nt" and proc.poll() is None:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=30)
    proc.kill()
    proc.wait(timeout=10)


def run_process(
    cmd: list[str],
    cwd: Path,
    log_path: Path,
    timeout_s: float,
    should_cancel: Callable[[], bool],
    env: dict[str, str] | None = None,
    memory_limit_mb: int | None = None,
) -> ProcessResult:
    """Run a fixed argument list (no shell). Stops on timeout, cancellation, or when the tool and the
    processes it started use more memory than the limit (default: AGNOGUARD_TOOL_MEMORY_MB)."""
    limit = settings.tool_memory_mb if memory_limit_mb is None else memory_limit_mb
    start = time.monotonic()
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env or tool_env(), creationflags=flags)
        timed_out = cancelled = out_of_memory = False
        last_check = 0.0
        try:
            while proc.poll() is None:
                now = time.monotonic()
                if now - start > timeout_s:
                    timed_out = True
                elif now - last_check > 1.0:
                    last_check = now
                    cancelled = should_cancel()
                    used = resources.tree_mb(proc.pid) if limit else None
                    if used is not None and used > limit:
                        out_of_memory = True
                        log.write(f"\nStopped by AgnoGuard: the tool used {used:.0f} MB, more than the {limit} MB limit.\n".encode())
                if timed_out or cancelled or out_of_memory:
                    kill_tree(proc)
                    break
                time.sleep(0.2)
        except BaseException:  # a failing should_cancel() or memory check must not leave the tool running
            kill_tree(proc)
            raise
    stopped = timed_out or cancelled or out_of_memory
    return ProcessResult(proc.returncode if not stopped else None, timed_out, cancelled, time.monotonic() - start, out_of_memory)


def same_origin_only(base: str) -> dict[str, list[Callable]]:
    """httpx event hooks that refuse any request leaving the target. Paths come from the tested
    app's own spec and pages, so they could name another host (and would carry its test login)."""
    allowed = origin(base)

    def check(request: httpx.Request) -> None:
        if allowed is None or origin(str(request.url)) != allowed:
            raise httpx.RequestError("Refused: the address is outside the test target.", request=request)

    return {"request": [check]}
