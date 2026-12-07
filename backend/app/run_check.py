"""Checked before anything is started: storage, memory, tools and settings.

Each check says what was found and, when it fails, what to do. A failed `blocking` check means the
build or the emulator is not started at all. Limits come from `.env` (0 turns a limit off).
"""

import ctypes
import os
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import readiness
from .config import settings


@dataclass(frozen=True)
class Check:
    id: str
    name: str
    ok: bool
    blocking: bool
    detail: str  # what was found
    fix: str = ""  # what to do, only when not ok


def free_memory_mb() -> int | None:
    """Physical memory free right now, or None when this system can't be asked."""
    if os.name == "nt":
        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), *((n, ctypes.c_ulonglong) for n in ("total", "available", "total_page", "available_page", "total_virtual", "available_virtual", "extended"))]

        status = Status(length=ctypes.sizeof(Status))
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        return int(status.available // 1024**2)
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def _disk(check_id: str, name: str, folder: Path, need_gb: float, setting: str) -> Check:
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    try:
        free = shutil.disk_usage(folder).free / 1024**3
    except OSError:
        return Check(check_id, name, False, True, f"{folder} can't be read", f"Check that the drive exists, or change {setting}.")
    ok = free >= need_gb
    where = folder.anchor or str(folder)
    return Check(check_id, name, ok, True, f"{free:.1f} GB free on {where} (needs {need_gb:g} GB)",
                 "" if ok else f"Free up space on {where}, or move this to another drive.")


def _drive_root(folder: Path) -> str:
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    return (folder.anchor or str(folder)).lower()


def build_checks() -> list[Check]:
    """Before building and running an app in Docker."""
    from .sandbox import docker  # late import: the sandbox imports this module

    available, detail = docker.status()
    checks = [Check("docker", "Docker", available, True, detail or "Running", "" if available else "Start Docker Desktop and wait until it says it is running.")]
    checks.append(_disk("storage", "Storage for AgnoGuard", settings.data_dir, settings.min_free_build_gb, "AGNOGUARD_DATA_DIR"))
    seen_drives = {_drive_root(settings.data_dir)}

    program_files = os.environ.get("ProgramFiles") or os.environ.get("ProgramW6432")
    if program_files:
        pf_path = Path(program_files)
        if _drive_root(pf_path) not in seen_drives:
            checks.append(_disk("program-files-storage", "Storage for Program Files", pf_path, settings.min_free_build_gb, "ProgramFiles"))
    return checks


def _device_connected() -> bool:
    from .testing.mobile import mobile_check as mobile  # late import: the adapter imports this module

    adb = mobile._find_sdk_tool("adb")
    return bool(adb and mobile._connected_adb_devices(adb, mobile._mobile_env(adb)))


def mobile_checks() -> list[Check]:
    """Before testing an Android app: on a connected phone or emulator, or on one started here."""
    tools = {t.id: t for t in readiness.check_build_tools()}
    device = _device_connected()

    def tool(tool_id: str, blocking: bool) -> Check:
        t = tools[tool_id]
        return Check(t.id, t.name, t.ok, blocking, t.detail, "" if t.ok else t.detail)

    checks = [
        Check("android-sdk", "Android SDK (adb)", tools["android-sdk"].ok, True, tools["android-sdk"].detail, "" if tools["android-sdk"].ok else tools["android-sdk"].detail),
        tool("maestro", True),
        tool("jdk", True),
    ]
    if device:
        checks.append(Check("device", "Android device", True, True, "A phone or emulator is already connected"))
    else:
        checks.append(tool("android-emulator", True))
        avd_home = Path(settings.android_avd_home) if settings.android_avd_home else Path.home() / ".android" / "avd"
        checks.append(_disk("emulator-storage", "Storage for the emulator", avd_home, settings.mobile_min_free_disk_gb, "AGNOGUARD_ANDROID_AVD_HOME"))
        free, need = free_memory_mb(), settings.mobile_min_free_memory_mb
        if free is None:
            checks.append(Check("memory", "Free memory", True, False, "Could not be measured on this system"))
        else:
            ok = free >= need
            checks.append(Check("memory", "Free memory", ok, True, f"{free} MB free (the emulator needs about {need} MB)",
                                "" if ok else "Close other programs (browsers, Docker Desktop), connect an Android phone instead, or use a computer with more memory."))
    internet = settings.mobile_sandbox_internet
    checks.append(Check("emulator-internet", "Internet for the app under test", internet, False,
                        "Allowed" if internet else "Off: sign-in codes and other server requests will fail",
                        "" if internet else "Set AGNOGUARD_MOBILE_SANDBOX_INTERNET=true if you trust this app."))
    return checks


def blockers(checks: list[Check]) -> list[Check]:
    return [c for c in checks if c.blocking and not c.ok]


def explain(checks: list[Check]) -> str:
    """Every blocking problem in one sentence each: what happened, then what to do."""
    return " ".join(f"{c.name}: {c.detail.rstrip('.')}. {c.fix if c.fix != c.detail else ''}".strip() for c in blockers(checks))


def report(checks: list[Check]) -> dict[str, Any]:
    return {"ok": not blockers(checks), "checks": [asdict(c) for c in checks]}
