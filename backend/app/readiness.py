"""What this computer has for building and testing apps, so a missing tool is shown before a run fails.

Read-only: it looks for tools and folders (and asks the emulator for its device list); it builds and
runs nothing. Where tools live comes from `.env` through the same lookups the test adapters use.
"""

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import settings


@dataclass(frozen=True)
class Tool:
    id: str
    name: str
    ok: bool
    detail: str  # what was found, or what to install and why


def _has_entries(folder: Path) -> bool:
    return folder.is_dir() and any(folder.iterdir())


def check_build_tools() -> list[Tool]:
    """Tools for building web and Android apps and running them on an emulator."""
    from .testing.adapters import mobile_ui_adapter as mobile  # late import: the adapter imports a lot

    adb, emulator, maestro = mobile._find_sdk_tool("adb"), mobile._find_sdk_tool("emulator"), mobile._find_maestro()
    env = mobile._mobile_env(adb)
    node = shutil.which("node")
    java = env.get("JAVA_HOME")
    sdk = Path(adb).parent.parent if adb else None

    def found(path: str | Path | None, missing: str) -> tuple[bool, str]:
        return (True, str(path)) if path else (False, missing)

    tools = [
        Tool("node", "Node.js", *found(node, "Not found: needed to build web and hybrid apps")),
        Tool("jdk", "Java (JDK)", *found(java, "Not found: set AGNOGUARD_JAVA_HOME (a JDK 17) for Android builds and Maestro")),
        Tool("android-sdk", "Android SDK", *found(sdk, "Not found: set AGNOGUARD_ANDROID_SDK_DIR")),
        Tool(
            "android-platforms",
            "Android platforms",
            *((True, "Installed") if sdk and _has_entries(sdk / "platforms") else (False, "None installed: add one with the SDK manager (needed to build an APK)")),
        ),
        Tool(
            "android-build-tools",
            "Android build-tools",
            *((True, "Installed") if sdk and _has_entries(sdk / "build-tools") else (False, "Not installed: add them with the SDK manager (needed to build and sign an APK)")),
        ),
        Tool("maestro", "Maestro", *found(maestro, "Not found: set AGNOGUARD_MAESTRO_PATH (runs the mobile UI tests)")),
    ]
    if emulator:
        try:
            listed = subprocess.run([emulator, "-list-avds"], capture_output=True, text=True, timeout=15, env=env).stdout.split()
        except (OSError, subprocess.TimeoutExpired):
            listed = []
        has_avd = settings.android_avd_name in listed
        tools.append(Tool("android-emulator", "Android emulator", has_avd, f"Device '{settings.android_avd_name}' ready" if has_avd else f"No device named '{settings.android_avd_name}': create it in Android Studio's Device Manager"))
    else:
        tools.append(Tool("android-emulator", "Android emulator", False, "Not found: install the emulator with the SDK manager"))
    return tools
