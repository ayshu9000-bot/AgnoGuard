"""Mobile UI / E2E testing adapter using an isolated Android Emulator + Maestro + AI-generated flows."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

from ... import ai_client, ai_settings
from ...config import settings
from .. import evidence, needs_input
from .base import AdapterOutcome, ResultData, RunContext, kill_tree, run_process, tool_env

TOOL = "maestro"
TOOL_VERSION = "1.0"


def _find_sdk_tool(name: str) -> str | None:
    """Locate adb or emulator: AGNOGUARD_ANDROID_SDK_DIR, ANDROID_HOME, the standard SDK folder, or PATH."""
    candidates: list[Path] = []
    if settings.android_sdk_dir:
        candidates.append(Path(settings.android_sdk_dir))
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(var):
            candidates.append(Path(os.environ[var]))
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.append(Path(local_app) / "Android" / "Sdk")

    sub = "platform-tools" if name == "adb" else "emulator"
    exe = f"{name}.exe" if os.name == "nt" else name
    for base in candidates:
        p = base / sub / exe
        if p.is_file():
            return str(p)
    return shutil.which(name)


def _find_maestro() -> str | None:
    """Locate Maestro CLI: AGNOGUARD_MAESTRO_PATH, its standard install folder (~/.maestro), or PATH."""
    candidates: list[Path] = []
    if settings.maestro_path:
        candidates.append(Path(settings.maestro_path))
    candidates.extend([
        Path.home() / ".maestro" / "bin" / "maestro.bat",
        Path.home() / ".maestro" / "bin" / "maestro",
    ])
    for p in candidates:
        if p.is_file():
            return str(p)
    return shutil.which("maestro")


def _mobile_env(adb_path: str | None) -> dict[str, str]:
    """Isolated environment for adb/emulator/maestro with no AgnoGuard secrets."""
    env = tool_env()
    extra_paths: list[str] = []
    if settings.android_avd_home:
        env["ANDROID_AVD_HOME"] = settings.android_avd_home
    if adb_path:
        adb_dir = str(Path(adb_path).parent)
        sdk_root = str(Path(adb_path).parent.parent)
        env["ANDROID_HOME"] = sdk_root
        env["ANDROID_SDK_ROOT"] = sdk_root
        extra_paths.append(adb_dir)
    # A JDK 17 for Maestro: AGNOGUARD_JAVA_HOME, JAVA_HOME, or Microsoft OpenJDK 17
    jdk_candidates = [Path(p) for p in (settings.java_home, os.environ.get("JAVA_HOME")) if p]
    jdk_root = Path(r"C:\Program Files\Microsoft")
    if jdk_root.is_dir():
        jdk_candidates.extend(sorted(jdk_root.glob("jdk-17*"), reverse=True))
    for d in jdk_candidates:
        if (d / "bin" / "java.exe").is_file():
            env["JAVA_HOME"] = str(d)
            extra_paths.append(str(d / "bin"))
            break
    if extra_paths:
        env["PATH"] = os.pathsep.join([*extra_paths, env.get("PATH", "")])
    return env


def _find_maestro_flows(root: Path) -> list[Path]:
    maestro_dir = root / ".maestro"
    if not maestro_dir.is_dir():
        return []
    return sorted(p for p in maestro_dir.rglob("*.y*ml") if p.is_file())[:10]


def platform_blocker(root: Path) -> str | None:
    """Why the Android emulator can't run this app, or None. iOS apps need a Mac simulator."""
    if any(root.glob("Payload/*.app")) or (root.name == "Payload" and any(root.glob("*.app"))):
        return "This is an iOS app (.ipa). UI tests need an iOS simulator on a Mac; only Android apps can be UI-tested here."
    has_android = any(root.rglob("AndroidManifest.xml")) or (root.parent / "artifact.apk").is_file()
    if not has_android and any(root.rglob("Info.plist")) and not any(root.rglob("build.gradle*")):
        return "This looks like an iOS project. UI tests need an iOS simulator on a Mac; only Android apps can be UI-tested here."
    return None


def android_package(root: Path) -> str | None:
    """The app's real Android package: its Gradle applicationId, else its manifest's package (text or compiled)."""
    return _app_id(root, [])


def generate_flow(ctx: RunContext, app_id: str | None) -> tuple[str | None, str | None]:
    """Ask the AI model for a starter Maestro smoke flow. The appId is always the app's real one."""
    if not ai_settings.status().get("configured"):
        return None, "No AI key configured to generate mobile UI journeys."
    if not app_id:
        return None, "The app's package name was not found, so no flow can be generated."
    frameworks = ctx.discovery.get("frameworks") or []
    prompt = (
        f"Write a short Maestro YAML smoke test for the Android app {app_id}.\n"
        f"Detected frameworks: {frameworks}\n"
        f"Output ONLY YAML: `appId: {app_id}`, then `---`, then steps starting with `- launchApp`. "
        "Use only steps that need no account (assertVisible, tapOn on visible text, back)."
    )
    try:
        text, _model = ai_client.chat("You are a Mobile QA Automation Agent writing Maestro YAML test flows.", prompt, max_tokens=600)
    except Exception as exc:  # noqa: BLE001 - reported in the run, never a pass
        return None, f"AI flow generation failed: {exc}"
    text = (text or "").strip()
    if text.startswith("```"):
        text = "\n".join(line for line in text.splitlines() if not line.strip().startswith("```")).strip()
    if "launchApp" not in text or "---" not in text:
        return None, "AI reply did not contain a valid Maestro flow."
    steps = text.split("---", 1)[1].strip()
    return f"appId: {app_id}\n---\n{steps}\n", None


_APP_ID = re.compile(r"^\s*appId\s*:\s*([A-Za-z0-9_.]+)", re.M)
_GRADLE_ID = re.compile(r"applicationId\s*=?\s*[\"']([A-Za-z0-9_.]+)[\"']")
# Maestro matches text by regular expression; these find the usual fields and buttons.
_USER_TEXT = "(?i).*(e-?mail|user ?name|login|phone).*"
_PASS_TEXT = "(?i).*password.*"
_SUBMIT_TEXT = "(?i)(log ?in|sign ?in|continue|submit)"


def _app_id(root: Path, flows: list[Path]) -> str | None:
    """The Android package to launch: from the app's own flows, its Gradle build, its manifest, or the APK."""
    for f in flows:
        if m := _APP_ID.search(f.read_text(encoding="utf-8", errors="replace")[:2000]):
            return m.group(1)
    for g in list(root.rglob("build.gradle*"))[:20]:
        if m := _GRADLE_ID.search(g.read_text(encoding="utf-8", errors="replace")):
            return m.group(1)
    from .android_manifest import ManifestError, parse_manifest  # noqa: PLC0415

    candidates: list[bytes] = [m.read_bytes() for m in list(root.rglob("AndroidManifest.xml"))[:20]]
    apk = root.parent / "artifact.apk"
    if apk.is_file():
        try:
            with zipfile.ZipFile(apk) as z:
                candidates.append(z.read("AndroidManifest.xml"))
        except (KeyError, zipfile.BadZipFile, OSError):
            pass
    for data in candidates:
        try:
            el = parse_manifest(data)
        except ManifestError:
            continue
        if el is not None and el.attrs.get("package"):
            return el.attrs["package"]
    return None


def _selector(value: str | None, fallback_text: str) -> str:
    """A Maestro selector: `id: ...` for resource ids, else `text: ...` (a regex)."""
    if value and value.startswith("id:"):
        return json.dumps({"id": value[3:].strip()})
    return json.dumps({"text": value or fallback_text})


def login_flow(app_id: str, login: dict[str, str]) -> str:
    """A Maestro flow that signs in. The username and password come from MAESTRO_AG_* environment
    variables, so they are never written to a file or put on a command line."""
    lines = [
        f"appId: {app_id}",
        "---",
        "- launchApp:",
        "    clearState: true",
        f"- tapOn: {_selector(login.get('username_field'), _USER_TEXT)}",
        "- inputText: ${MAESTRO_AG_USERNAME}",
        f"- tapOn: {_selector(login.get('password_field'), _PASS_TEXT)}",
        "- inputText: ${MAESTRO_AG_PASSWORD}",
        "- hideKeyboard",
        f"- tapOn: {_selector(login.get('submit_button'), _SUBMIT_TEXT)}",
    ]
    if login.get("success_text"):
        lines += ["- extendedWaitUntil:", f"    visible: {json.dumps(login['success_text'])}", "    timeout: 15000"]
    else:
        lines += ["- waitForAnimationToEnd", "- assertNotVisible:", f"    text: {json.dumps(_PASS_TEXT)}"]
    return "\n".join(lines) + "\n"


def _connected_adb_devices(adb_path: str, env: dict[str, str]) -> list[str]:
    try:
        out = subprocess.run([adb_path, "devices"], capture_output=True, text=True, timeout=10, env=env)
        devices: list[str] = []
        for line in out.stdout.splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "device":
                devices.append(parts[0])
        return devices
    except Exception:
        return []


def _boot_ephemeral_emulator(
    adb_path: str,
    emulator_path: str,
    avd_name: str,
    env: dict[str, str],
    log_lines: list[str],
    should_cancel,
) -> tuple[str | None, subprocess.Popen[bytes] | None]:
    """Start an ephemeral, wiped Android emulator and wait for boot completion."""
    cmd = [
        emulator_path,
        "-avd", avd_name,
        *([] if settings.mobile_show_emulator else ["-no-window"]),
        "-no-audio",
        "-no-snapshot",
        "-wipe-data",
        "-no-boot-anim",
        "-gpu", "swiftshader_indirect",
    ]
    if not settings.mobile_sandbox_internet:
        cmd.extend(["-http-proxy", "http://127.0.0.1:0"])

    log_lines.append(f"[emulator] Starting ephemeral AVD '{avd_name}' (wiped, headless)...")
    output = tempfile.TemporaryFile()  # the emulator says why it could not start
    proc = subprocess.Popen(cmd, stdout=output, stderr=subprocess.STDOUT, env=env)
    deadline = time.monotonic() + settings.mobile_boot_timeout_s
    while time.monotonic() < deadline:
        if should_cancel():
            kill_tree(proc)
            return None, None
        if proc.poll() is not None:
            output.seek(0)
            said = output.read().decode("utf-8", errors="replace")
            fatal = next((line.split("|", 1)[-1].strip() for line in said.splitlines() if line.startswith(("FATAL", "ERROR"))), "")
            log_lines.append(f"[emulator] Emulator exited early with code {proc.returncode}. {fatal}".rstrip())
            return None, None
        devices = _connected_adb_devices(adb_path, env)
        if devices:
            serial = devices[0]
            try:
                booted = subprocess.run(
                    [adb_path, "-s", serial, "shell", "getprop", "sys.boot_completed"],
                    capture_output=True, text=True, timeout=5, env=env,
                )
                if booted.stdout.strip() == "1":
                    log_lines.append(f"[emulator] Booted {serial} cleanly.")
                    return serial, proc
            except Exception:
                pass
        time.sleep(2)
    kill_tree(proc)
    log_lines.append("[emulator] Timed out waiting for Android emulator boot.")
    return None, None


def _isolate_network(adb_path: str, serial: str, env: dict[str, str], log_lines: list[str]) -> None:
    """Disable Wi-Fi and cellular data inside the emulator so untrusted apps cannot leak data."""
    if settings.mobile_sandbox_internet:
        return
    for cmd in (["shell", "svc", "wifi", "disable"], ["shell", "svc", "data", "disable"]):
        subprocess.run([adb_path, "-s", serial, *cmd], capture_output=True, timeout=10, env=env)
    log_lines.append("[sandbox] Network isolated: Wi-Fi and mobile data disabled inside emulator.")


def _screen_question(ctx: RunContext, adb_path: str, serial: str, env: dict[str, str], package: str, continuing: bool, log_lines: list[str], artifacts: list[dict]) -> dict | None:
    """Open the app (or type the owner's answers into it). If its screen asks for something, the question
    for the owner: the fields are the ones on that screen."""
    from . import mobile_signin  # noqa: PLC0415
    from .mobile_crawler import AdbUiAutomatorDriver  # noqa: PLC0415

    driver = AdbUiAutomatorDriver(adb_path, serial, env)
    problem = None
    if continuing:
        ctx.progress("Typing your answers into the app")
        problem = mobile_signin.fill_and_submit(driver, package, ctx.input_values, ctx.should_cancel)
    else:
        ctx.progress("Opening the app")
        driver._run(["shell", "pm", "clear", package])
        driver.launch_app(package)
    questions, _, texts = mobile_signin.wait_for_screen(driver, package, ctx.should_cancel)
    log_lines.append(f"[screen] {len(questions)} input field(s): {[q['label'] for q, _ in questions]}")
    if not questions:
        return None
    shot = ctx.work_dir / "wall.png"
    if driver.capture_screenshot(shot):
        art = evidence.store_file(ctx.run_id, shot, "ui-shot-wall.png", "screenshot", "Screenshot · where it stopped", sanitize=False)
        if art:
            artifacts.append(art)
    reason = "The app's screen asks for: " + ", ".join(q["label"] for q, _ in questions) + "."
    if problem:
        reason = f"{problem} {reason}"
    elif continuing and texts:
        reason += " The screen says: " + " · ".join(texts)[:200]
    if not settings.mobile_sandbox_internet:
        reason += " The emulator has no internet, so anything the app must send (such as a code request) will fail."
    state = ctx.work_dir / "pause-state"
    state.mkdir(exist_ok=True)
    (state / "pause.json").write_text(json.dumps({"serial": serial}), encoding="utf-8")
    needs_input.save_pause(ctx.run_id, state)
    return {
        "kind": "app-screen", "label": "What the app asks for", "reason": reason[:600], "path": package, "stage": "sign-in",
        "fields": [q for q, _ in questions][:8], "help": None, "screenshot": None, "pagesDone": 0, "pagesWaiting": 0,
    }


def run_mobile_ui(ctx: RunContext) -> AdapterOutcome:
    """Execute Maestro mobile UI flows inside an ephemeral, network-isolated Android emulator."""
    outcome = lambda status, detail=None, **kw: AdapterOutcome(status=status, tool=TOOL, tool_version=TOOL_VERSION, detail=detail, **kw)  # noqa: E731
    log_lines: list[str] = ["[maestro] Starting Mobile UI / E2E check"]

    if ctx.product_root is None or not ctx.product_root.is_dir():
        return outcome("blocked", "No mobile source or artifact found.")
    if why := platform_blocker(ctx.product_root):
        return outcome("blocked", why, results=[ResultData(name="Mobile UI / E2E (Maestro)", status="blocked", description=why)])

    adb_path = _find_sdk_tool("adb")
    emulator_path = _find_sdk_tool("emulator")
    maestro_bin = _find_maestro()
    env = _mobile_env(adb_path)

    log_lines.append(f"[maestro] ADB: {adb_path or 'not found'}")
    log_lines.append(f"[maestro] Emulator: {emulator_path or 'not found'}")
    log_lines.append(f"[maestro] Maestro CLI: {maestro_bin or 'not found'}")

    if not maestro_bin or not adb_path:
        reason = "Maestro CLI is not installed." if not maestro_bin else "Android SDK platform-tools (adb) not found."
        log_lines.append(f"[maestro] Blocked: {reason}")
        art = evidence.store_text(ctx.run_id, "maestro.log", "\n".join(log_lines), "log", "Maestro Mobile UI Log", secrets=ctx.secrets)
        return outcome(
            "blocked",
            reason,
            artifacts=[art] if art else [],
            results=[ResultData(name="Mobile UI / E2E (Maestro)", status="blocked", description=reason)],
        )

    from ... import run_check  # noqa: PLC0415

    checks = run_check.mobile_checks()
    log_lines += [f"[check] {'OK' if c.ok else 'PROBLEM'} {c.name}: {c.detail}" for c in checks]
    if problems := run_check.blockers(checks):  # the emulator is not started on a computer that can't run it
        why = f"This computer can't run the Android test yet. {run_check.explain(checks)}"
        art = evidence.store_text(ctx.run_id, "maestro.log", "\n".join(log_lines), "log", "Maestro Mobile UI Log", secrets=ctx.secrets)
        return outcome("blocked", why[:480], artifacts=[art] if art else [], results=[ResultData(name=c.name, status="blocked", description=f"{c.detail}. {c.fix}") for c in problems])

    flows = _find_maestro_flows(ctx.product_root)
    if not flows:
        log_lines.append("[maestro] No .maestro/*.yaml flows found; requesting AI-generated smoke flow...")
        yaml_text, err = generate_flow(ctx, android_package(ctx.product_root))
        if yaml_text:
            generated = ctx.work_dir / "ai_smoke_flow.yaml"
            generated.write_text(yaml_text, encoding="utf-8")
            flows = [generated]
            log_lines.append("[maestro] AI generated starter Maestro smoke flow.")
        else:
            log_lines.append(f"[maestro] {err}")

    devices = _connected_adb_devices(adb_path, env)
    started_proc: subprocess.Popen[bytes] | None = None
    serial = devices[0] if devices else None

    if not serial and emulator_path:
        ctx.progress("Booting isolated Android emulator")
        serial, started_proc = _boot_ephemeral_emulator(adb_path, emulator_path, settings.android_avd_name, env, log_lines, ctx.should_cancel)

    if not serial:
        why = next((line.removeprefix("[emulator] ") for line in reversed(log_lines) if line.startswith(("[emulator] Emulator exited", "[emulator] Timed out"))), "")
        reason = f"No Android Emulator or ADB device is running. {why}".strip()[:480]
        log_lines.append(f"[maestro] Blocked: {reason}")
        art = evidence.store_text(ctx.run_id, "maestro.log", "\n".join(log_lines), "log", "Maestro Mobile UI Log", secrets=ctx.secrets)
        return outcome("blocked", reason, artifacts=[art] if art else [], results=[ResultData(name="Mobile UI / E2E (Maestro)", status="blocked", description=reason)])

    artifacts: list[dict] = []
    results: list[ResultData] = []
    waiting: dict | None = None
    # Continuing after an answer: the app is still on the screen that asked, so nothing is reinstalled.
    continuing = ctx.resuming and bool(ctx.input_values) and not started_proc
    try:
        _isolate_network(adb_path, serial, env, log_lines)

        ws_parent = ctx.product_root.parent
        apk_path = ws_parent / "artifact.apk"
        if apk_path.is_file() and not continuing:
            ctx.progress("Installing APK into isolated emulator")
            log_lines.append(f"[maestro] Installing {apk_path.name} onto {serial}...")
            inst = subprocess.run([adb_path, "-s", serial, "install", "-r", str(apk_path)], capture_output=True, text=True, timeout=60, env=env)
            if inst.returncode != 0:
                why = f"The app could not be installed on the device: {inst.stderr.strip()[-300:]}"
                log_lines.append(f"[maestro] {why}")
                return outcome("blocked", why[:480], results=[ResultData(name="Install app", status="blocked", description=why)])

        maestro_log = ctx.work_dir / "maestro_run.log"
        login_failed: str | None = None
        # The saved test login is scripted only when its fields were named; otherwise the screen is read and asked about.
        scripted = bool(ctx.login and ctx.login.get("username_field") and ctx.login.get("password_field"))
        package = _app_id(ctx.product_root, flows)
        if not scripted and not ctx.skip_walls and package:
            from .mobile_signin import ScreenUnreadable  # noqa: PLC0415

            try:
                waiting = _screen_question(ctx, adb_path, serial, env, package, continuing, log_lines, artifacts)
            except ScreenUnreadable as exc:  # nothing was seen, so nothing is run or passed
                log_lines.append(f"[screen] {exc}")
                art = evidence.store_text(ctx.run_id, "maestro.log", "\n".join(log_lines), "log", "Maestro Mobile UI Log", secrets=ctx.secrets)
                return outcome("blocked", str(exc), artifacts=artifacts + ([art] if art else []), results=[ResultData(name="App screen", status="blocked", description=str(exc))])
            if waiting:
                art = evidence.store_text(ctx.run_id, "maestro.log", "\n".join(log_lines), "log", "Maestro Mobile UI Log", secrets=ctx.secrets)
                return outcome("needs-input", waiting["reason"], artifacts=artifacts + ([art] if art else []), pause=waiting)
        if scripted:
            app_id = _app_id(ctx.product_root, flows)
            if app_id is None:
                login_failed = "Could not find the app's package name (no appId in flows, no applicationId, no manifest package)."
            else:
                ctx.progress("Maestro: signing in with the test login")
                flow_path = ctx.work_dir / "agnoguard-login.yaml"
                flow_path.write_text(login_flow(app_id, ctx.login), encoding="utf-8")
                login_env = {**env, "MAESTRO_AG_USERNAME": ctx.login["username"], "MAESTRO_AG_PASSWORD": ctx.login["password"]}
                proc = run_process([maestro_bin, "test", str(flow_path)], cwd=ctx.product_root, log_path=maestro_log, timeout_s=settings.mobile_flow_timeout_s, should_cancel=ctx.should_cancel, env=login_env)
                output = maestro_log.read_text(encoding="utf-8", errors="replace") if maestro_log.is_file() else ""
                log_lines.append(f"\n--- sign in (exit={proc.exit_code}) ---\n{output[-4000:]}")
                if proc.exit_code != 0 or proc.timed_out:
                    login_failed = "The sign-in flow did not finish: a field or button was not found, or the app refused the account. See the Maestro log."
            if login_failed:
                results.append(ResultData(name="Login", status="blocked", severity="high", code="MOBILE-LOGIN", expected="Signed in with the product's test login", actual=login_failed, description="Login failed, so the flows after it were not run."))
            else:
                results.append(ResultData(name="Login", status="passed", code="MOBILE-LOGIN", description=f"Signed in to {app_id} with the test account."))
        elif ctx.login_note:
            results.append(ResultData(name="Login", status="skipped", code="MOBILE-LOGIN", description=ctx.login_note))

        if continuing:
            flows = []  # a flow restarts the app and would sign out again
        for flow in flows if not login_failed else []:
            ctx.progress(f"Maestro: {flow.name}")
            proc = run_process(
                [maestro_bin, "test", str(flow)],
                cwd=ctx.product_root,
                log_path=maestro_log,
                timeout_s=settings.mobile_flow_timeout_s,
                should_cancel=ctx.should_cancel,
                env=env,
            )
            output = maestro_log.read_text(encoding="utf-8", errors="replace") if maestro_log.is_file() else ""
            log_lines.append(f"\n--- {flow.name} (exit={proc.exit_code}) ---\n{output[-4000:]}")
            if proc.cancelled:
                break
            passed = proc.exit_code == 0 and not proc.timed_out
            results.append(
                ResultData(
                    name=f"Maestro Flow: {flow.name}",
                    status="passed" if passed else "failed",
                    severity="medium" if not passed else "info",
                    description="Maestro flow passed." if passed
                    else f"Maestro did not finish within {settings.mobile_flow_timeout_s} s." if proc.timed_out
                    else (output[-300:] or f"Maestro exited with code {proc.exit_code}"),
                )
            )

        if login_failed:
            results += [ResultData(name=f"Maestro Flow: {f.name}", status="blocked", description="Not run: login failed.") for f in flows]

        if (ctx.options or {}).get("crawl", True):
            from . import mobile_crawler

            app_pkg = _app_id(ctx.product_root, flows)
            if app_pkg:
                ctx.progress("Crawling mobile application screens")
                crawl_out = mobile_crawler.run_mobile_crawl(
                    ctx,
                    driver=mobile_crawler.AdbUiAutomatorDriver(adb_path, serial, env),
                )
                results.extend(crawl_out.results)
                artifacts.extend(crawl_out.artifacts)

        # A device that vanished mid-run says nothing about the app: not a failure of the app, and not a result.
        if serial not in _connected_adb_devices(adb_path, env):
            why = "The Android device stopped during the test (often too little free memory), so the app was not tested."
            log_lines.append(f"[maestro] {why}")
            art = evidence.store_text(ctx.run_id, "maestro.log", "\n".join(log_lines), "log", "Maestro Mobile UI Log", secrets=ctx.secrets)
            return outcome("blocked", why, artifacts=artifacts + ([art] if art else []), results=[ResultData(name="Android device", status="blocked", description=why)])

        # Capture screenshot of emulator screen for Live App & UI preview
        try:
            cap = subprocess.run([adb_path, "-s", serial, "exec-out", "screencap", "-p"], capture_output=True, timeout=15, env=env)
            if cap.returncode == 0 and cap.stdout:
                shot_path = ctx.work_dir / "mobile-screen.png"
                shot_path.write_bytes(cap.stdout)
                shot_art = evidence.store_file(ctx.run_id, shot_path, "mobile-screen.png", "screenshot", "Mobile Emulator Screen", secrets=ctx.secrets)
                if shot_art:
                    artifacts.append(shot_art)
        except Exception:
            pass
    finally:
        if started_proc is not None and waiting is None:  # while waiting, the app stays on its screen
            log_lines.append(f"[emulator] Stopping and wiping ephemeral emulator {serial}...")
            subprocess.run([adb_path, "-s", serial, "emu", "kill"], capture_output=True, timeout=15, env=env)
            try:
                started_proc.wait(timeout=10)
            except Exception:
                kill_tree(started_proc)

    art = evidence.store_text(ctx.run_id, "maestro.log", "\n".join(log_lines), "log", "Maestro Mobile UI Log", secrets=ctx.secrets)
    if art:
        artifacts.append(art)
    return outcome("completed", None, artifacts=artifacts, results=results)
