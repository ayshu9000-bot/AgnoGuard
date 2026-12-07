"""Standalone Mobile Application Crawler for AgnoGuard.

Automatically explores Android (and Appium-backed iOS) applications, discovers
screens, classifies UI states (login, OTP, home, settings, forms, drawers,
errors, permissions), interacts safely within the authorised app boundary, and
produces structured navigation & coverage reports for AgnoGuard's QA engine.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx
from pydantic import BaseModel, Field

from ...config import settings
from .. import evidence
from . import visual_diff
from ..mobile import healer
from ..base import AdapterOutcome, ResultData, RunContext, kill_tree
from ..mobile.mobile_check import (
    _boot_ephemeral_emulator,
    _connected_adb_devices,
    _find_sdk_tool,
    _isolate_network,
    _mobile_env,
    android_package,
    platform_blocker,
)

log = logging.getLogger(__name__)

ScreenKind = Literal[
    "login",
    "otp",
    "captcha",
    "home",
    "settings",
    "form",
    "drawer_menu",
    "permission",
    "error",
    "content",
]

_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")

_DESTRUCTIVE_KEYWORDS = (
    "delete account",
    "remove account",
    "delete",
    "erase",
    "wipe",
    "uninstall",
    "pay now",
    "checkout",
    "purchase",
    "buy now",
    "transfer",
    "send money",
    "confirm payment",
    "log out",
    "logout",
    "sign out",
    "deactivate",
    "reset all",
)

_LOGIN_KEYWORDS = ("login", "log in", "sign in", "signin", "username", "password", "forgot password")
_OTP_KEYWORDS = ("otp", "verification code", "verify code", "one-time", "enter code", "2fa", "resend code")
_CAPTCHA_KEYWORDS = ("captcha", "verify you are human", "recaptcha", "hcaptcha", "i'm not a robot")
_SETTINGS_KEYWORDS = ("settings", "preferences", "account settings", "profile", "notifications", "privacy")
_DRAWER_KEYWORDS = ("drawer", "navigation menu", "open navigation", "menu")
_ERROR_KEYWORDS = ("something went wrong", "unexpected error", "network error", "connection failed", "crash", "try again")
_PERMISSION_PACKAGES = ("com.android.permissioncontroller", "com.google.android.permissioncontroller", "com.android.packageinstaller")
_PERMISSION_ALLOW_TEXTS = ("while using the app", "only this time", "allow", "ok", "continue")


# ── Models ───────────────────────────────────────────────────────────────────


class MobileCrawlOptions(BaseModel):
    max_screens: int = Field(15, ge=1, le=60, alias="maxScreens")
    max_depth: int = Field(4, ge=1, le=10, alias="maxDepth")
    max_seconds: int = Field(120, ge=15, le=600, alias="maxSeconds")
    allow_form_submit: bool = Field(False, alias="allowFormSubmit")
    appium_url: str | None = Field(default=None, alias="appiumUrl")
    platform: Literal["android", "ios"] = "android"

    model_config = {"populate_by_name": True}


@dataclass
class UIElement:
    element_id: str
    text: str
    content_desc: str
    resource_id: str
    class_name: str
    package: str
    bounds: tuple[int, int, int, int]
    clickable: bool = False
    editable: bool = False
    scrollable: bool = False
    enabled: bool = True
    password: bool = False

    @property
    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.bounds
        return ((x1 + x2) // 2, (y1 + y2) // 2)

    @property
    def label(self) -> str:
        return self.text or self.content_desc or self.resource_id.split("/")[-1] or self.class_name.split(".")[-1]

    @property
    def is_interactive(self) -> bool:
        return self.enabled and (self.clickable or self.editable or self.scrollable)


@dataclass
class ScreenNode:
    screen_id: str
    fingerprint: str
    kind: ScreenKind
    package: str
    activity: str
    depth: int
    element_count: int
    interactive_count: int
    screenshot_name: str | None = None
    labels_preview: list[str] = field(default_factory=list)


class CrawlReport(BaseModel):
    app_id: str = Field(alias="appId")
    driver_used: str = Field(alias="driverUsed")
    crawl_status: Literal["completed", "partial_auth_wall", "blocked", "failed"] = Field(alias="crawlStatus")
    test_outcome: Literal["passed", "incomplete", "failed"] = Field(alias="testOutcome")
    total_screens_discovered: int = Field(alias="totalScreensDiscovered")
    total_screens_visited: int = Field(alias="totalScreensVisited")
    interactive_elements_identified: int = Field(alias="interactiveElementsIdentified")
    screens: list[dict[str, Any]] = Field(default_factory=list)
    navigation_paths: list[dict[str, Any]] = Field(default_factory=list, alias="navigationPaths")
    unexplored_screens: list[dict[str, Any]] = Field(default_factory=list, alias="unexploredScreens")
    auth_barriers: list[dict[str, Any]] = Field(default_factory=list, alias="authBarriers")
    failed_interactions: list[dict[str, Any]] = Field(default_factory=list, alias="failedInteractions")
    healed_interactions: list[dict[str, Any]] = Field(default_factory=list, alias="healedInteractions")
    visual_regressions: list[dict[str, Any]] = Field(default_factory=list, alias="visualRegressions")
    security_opportunities: list[dict[str, Any]] = Field(default_factory=list, alias="securityOpportunities")
    duration_seconds: float = Field(alias="durationSeconds")

    model_config = {"populate_by_name": True}


# ── Driver Abstraction (ADB+UIAutomator & Optional Appium) ───────────────────


class MobileDriver(Protocol):
    name: str

    def launch_app(self, app_id: str) -> bool: ...
    def current_package_and_activity(self) -> tuple[str, str]: ...
    def dump_hierarchy_xml(self) -> str: ...
    def tap(self, x: int, y: int) -> bool: ...
    def press_back(self) -> bool: ...
    def capture_screenshot(self, dest: Path) -> bool: ...


class AdbUiAutomatorDriver:
    """Default Android driver using ADB + UIAutomator XML dumps."""

    name = "adb+uiautomator"

    def __init__(self, adb_path: str, serial: str, env: dict[str, str]):
        self.adb_path = adb_path
        self.serial = serial
        self.env = env

    def _run(self, args: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            [self.adb_path, "-s", self.serial, *args],
            capture_output=True,
            timeout=timeout,
            env=self.env,
        )

    def launch_app(self, app_id: str) -> bool:
        proc = self._run(["shell", "monkey", "-p", app_id, "-c", "android.intent.category.LAUNCHER", "1"], timeout=20.0)
        time.sleep(1.5)
        return proc.returncode == 0

    def current_package_and_activity(self) -> tuple[str, str]:
        proc = self._run(["shell", "dumpsys", "window", "windows"], timeout=10.0)
        text = proc.stdout.decode("utf-8", errors="replace")
        m = re.search(r"mCurrentFocus=Window\{[^\}]+\s+([^\s/]+)/([^\s\}]+)", text)
        if m:
            return m.group(1), m.group(2)
        return "", ""

    def dump_hierarchy_xml(self) -> str:
        self._run(["shell", "uiautomator", "dump", "/sdcard/agnoguard_ui.xml"], timeout=15.0)
        cat = self._run(["exec-out", "cat", "/sdcard/agnoguard_ui.xml"], timeout=10.0)
        return cat.stdout.decode("utf-8", errors="replace")

    def tap(self, x: int, y: int) -> bool:
        proc = self._run(["shell", "input", "tap", str(x), str(y)], timeout=10.0)
        time.sleep(0.8)
        return proc.returncode == 0

    def press_back(self) -> bool:
        proc = self._run(["shell", "input", "keyevent", "KEYCODE_BACK"], timeout=10.0)
        time.sleep(0.6)
        return proc.returncode == 0

    def capture_screenshot(self, dest: Path) -> bool:
        proc = self._run(["exec-out", "screencap", "-p"], timeout=15.0)
        if proc.returncode == 0 and proc.stdout.startswith(b"\x89PNG"):
            dest.write_bytes(proc.stdout)
            return True
        return False


class AppiumDriver:
    """Optional W3C WebDriver HTTP driver for Appium (Android UIAutomator2 or iOS XCUITest)."""

    name = "appium"

    def __init__(self, server_url: str, session_id: str):
        self.base = f"{server_url.rstrip('/')}/session/{session_id}"

    def launch_app(self, app_id: str) -> bool:
        r = httpx.post(f"{self.base}/appium/app/activate", json={"bundleId": app_id, "appId": app_id}, timeout=15.0)
        return r.status_code < 400

    def current_package_and_activity(self) -> tuple[str, str]:
        pkg_r = httpx.get(f"{self.base}/appium/device/current_package", timeout=10.0)
        act_r = httpx.get(f"{self.base}/appium/device/current_activity", timeout=10.0)
        pkg = pkg_r.json().get("value", "") if pkg_r.status_code == 200 else ""
        act = act_r.json().get("value", "") if act_r.status_code == 200 else ""
        return str(pkg), str(act)

    def dump_hierarchy_xml(self) -> str:
        r = httpx.get(f"{self.base}/source", timeout=15.0)
        return str(r.json().get("value", "")) if r.status_code == 200 else ""

    def tap(self, x: int, y: int) -> bool:
        payload = {
            "actions": [{
                "type": "pointer",
                "id": "finger1",
                "parameters": {"pointerType": "touch"},
                "actions": [
                    {"type": "pointerMove", "duration": 0, "x": x, "y": y},
                    {"type": "pointerDown", "button": 0},
                    {"type": "pointerUp", "button": 0},
                ],
            }]
        }
        r = httpx.post(f"{self.base}/actions", json=payload, timeout=10.0)
        return r.status_code < 400

    def press_back(self) -> bool:
        r = httpx.post(f"{self.base}/back", json={}, timeout=10.0)
        return r.status_code < 400

    def capture_screenshot(self, dest: Path) -> bool:
        import base64

        r = httpx.get(f"{self.base}/screenshot", timeout=15.0)
        if r.status_code == 200 and r.json().get("value"):
            dest.write_bytes(base64.b64decode(r.json()["value"]))
            return True
        return False


# ── XML Parsing, Classification & Safety ─────────────────────────────────────


def parse_uiautomator_xml(xml_text: str) -> list[UIElement]:
    """Parse UIAutomator (or Appium XML) into structured UIElement objects."""
    if not xml_text or "<" not in xml_text:
        return []
    start = xml_text.find("<")
    try:
        root = ET.fromstring(xml_text[start:])
    except ET.ParseError:
        return []

    elements: list[UIElement] = []
    for idx, node in enumerate(root.iter("node")):
        m = _BOUNDS_RE.search(node.attrib.get("bounds", ""))
        bounds = (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))) if m else (0, 0, 0, 0)
        elements.append(
            UIElement(
                element_id=f"el_{idx}",
                text=node.attrib.get("text", "").strip(),
                content_desc=node.attrib.get("content-desc", "").strip(),
                resource_id=node.attrib.get("resource-id", "").strip(),
                class_name=node.attrib.get("class", "").strip(),
                package=node.attrib.get("package", "").strip(),
                bounds=bounds,
                clickable=node.attrib.get("clickable", "false").lower() == "true",
                editable="EditText" in node.attrib.get("class", "") or "TextField" in node.attrib.get("class", ""),
                scrollable=node.attrib.get("scrollable", "false").lower() == "true",
                enabled=node.attrib.get("enabled", "true").lower() == "true",
                password=node.attrib.get("password", "false").lower() == "true",
            )
        )
    return elements


def classify_screen(elements: list[UIElement], package: str, activity: str) -> ScreenKind:
    """Classify the current mobile screen from its UI elements and package/activity."""
    all_text = " ".join(
        f"{el.text} {el.content_desc} {el.resource_id}".lower() for el in elements
    ) + f" {activity.lower()}"

    if package in _PERMISSION_PACKAGES or any(k in all_text for k in ("allow ", "permission", "while using the app")):
        if any(el.text.lower() in _PERMISSION_ALLOW_TEXTS for el in elements):
            return "permission"
    if any(k in all_text for k in _CAPTCHA_KEYWORDS):
        return "captcha"
    if any(k in all_text for k in _OTP_KEYWORDS):
        return "otp"
    if any(el.password for el in elements) or any(k in all_text for k in _LOGIN_KEYWORDS):
        return "login"
    if any(k in all_text for k in _ERROR_KEYWORDS):
        return "error"
    if any(k in activity.lower() for k in ("main", "home", "dashboard")):
        return "home"
    if any("drawerlayout" in el.class_name.lower() or k in all_text for el in elements for k in _DRAWER_KEYWORDS):
        return "drawer_menu"
    if sum(1 for el in elements if el.editable) >= 2:
        return "form"
    if any(k in all_text for k in _SETTINGS_KEYWORDS):
        return "settings"
    if "bottom" in all_text or "tab" in all_text:
        return "home"
    return "content"


def check_element_safety(
    el: UIElement,
    screen_kind: ScreenKind,
    authorised_app_id: str,
    allow_form_submit: bool,
) -> tuple[bool, str | None]:
    """Return (allowed, block_reason). Enforces AgnoGuard mobile crawler safety rules."""
    if el.package and el.package != authorised_app_id and el.package not in _PERMISSION_PACKAGES:
        return False, f"Outside authorised app scope ({el.package})"

    text_blob = f"{el.text} {el.content_desc} {el.resource_id}".lower()
    for kw in _DESTRUCTIVE_KEYWORDS:
        if kw in text_blob:
            return False, f"Blocked by safety policy (sensitive/destructive keyword: '{kw}')"

    if screen_kind in ("login", "otp", "captcha"):
        return False, f"Authentication/bot barrier ({screen_kind}): requires user intervention"

    if screen_kind == "form" and not allow_form_submit:
        if any(w in text_blob for w in ("submit", "save", "confirm", "send", "register", "create")):
            return False, "Form submission requires user approval (allowFormSubmit=false)"

    if not el.is_interactive:
        return False, "Element is not interactive or is disabled"

    return True, None


def _screen_fingerprint(package: str, activity: str, elements: list[UIElement]) -> str:
    sig = [f"{package}:{activity}"]
    for el in elements[:60]:
        if el.is_interactive or el.text or el.resource_id:
            sig.append(f"{el.class_name}|{el.resource_id}|{el.text[:30]}|{el.clickable}")
    return hashlib.sha256("\n".join(sig).encode("utf-8")).hexdigest()[:16]


# ── Crawler Engine ───────────────────────────────────────────────────────────


class MobileCrawlerEngine:
    """Bounded BFS explorer for authorised mobile applications."""

    def __init__(
        self,
        driver: MobileDriver,
        app_id: str,
        opts: MobileCrawlOptions,
        work_dir: Path,
        run_id: str,
        secrets: list[str],
        should_cancel: Any,
        product_id: str = "",
    ):
        self.driver = driver
        self.app_id = app_id
        self.opts = opts
        self.work_dir = work_dir
        self.run_id = run_id
        self.secrets = secrets
        self.should_cancel = should_cancel
        self.product_id = product_id

        self.screens: dict[str, ScreenNode] = {}
        self.navigation_paths: list[dict[str, Any]] = []
        self.unexplored: list[dict[str, Any]] = []
        self.auth_barriers: list[dict[str, Any]] = []
        self.failed_interactions: list[dict[str, Any]] = []
        self.healed_interactions: list[dict[str, Any]] = []
        self.visual_regressions: list[dict[str, Any]] = []
        self.security_opportunities: list[dict[str, Any]] = []
        self.artifacts: list[dict[str, Any]] = []
        self.logs: list[str] = []
        self.total_interactive = 0

    def _capture(self, screen_id: str, screen_key: str = "") -> str | None:
        shot_name = f"crawl-{screen_id}.png"
        dest = self.work_dir / shot_name
        if self.driver.capture_screenshot(dest):
            if self.product_id:
                diff = visual_diff.compare_with_baseline(self.product_id, screen_key or screen_id, dest)
                if diff.get("status") == "drift_detected":
                    self.visual_regressions.append({"screenId": screen_id, **diff})
                    self.logs.append(f"[visual] Drift detected on {screen_id}: {diff.get('driftPercent')}%")
            art = evidence.store_file(self.run_id, dest, shot_name, "screenshot", f"Mobile Screen {screen_id}", secrets=self.secrets)
            if art:
                self.artifacts.append(art)
            return shot_name
        return None

    def _observe(self, depth: int) -> tuple[ScreenNode, list[UIElement]]:
        pkg, act = self.driver.current_package_and_activity()
        xml = self.driver.dump_hierarchy_xml()
        elements = parse_uiautomator_xml(xml)
        pkg = pkg or (elements[0].package if elements else self.app_id)
        fp = _screen_fingerprint(pkg, act, elements)
        if fp in self.screens:
            return self.screens[fp], elements

        sid = f"scr_{len(self.screens) + 1:02d}"
        kind = classify_screen(elements, pkg, act)
        interactive = [el for el in elements if el.is_interactive]
        self.total_interactive += len(interactive)
        shot = self._capture(sid, f"{kind}_{act or sid}")
        node = ScreenNode(
            screen_id=sid,
            fingerprint=fp,
            kind=kind,
            package=pkg,
            activity=act,
            depth=depth,
            element_count=len(elements),
            interactive_count=len(interactive),
            screenshot_name=shot,
            labels_preview=[el.label for el in interactive[:8]],
        )
        self.screens[fp] = node
        if kind == "login":
            self.security_opportunities.append({
                "type": "auth_testing",
                "screenId": sid,
                "activity": act,
                "masvsRef": "MASVS-AUTH-1",
                "recommendedChecks": ["empty_login", "invalid_login", "account_enumeration", "token_lifecycle"],
            })
        elif kind == "otp":
            self.security_opportunities.append({
                "type": "otp_verification_testing",
                "screenId": sid,
                "activity": act,
                "masvsRef": "MASVS-AUTH-2",
                "recommendedChecks": ["otp_rate_limit", "otp_expiry", "otp_replay"],
            })
        elif kind == "form":
            self.security_opportunities.append({
                "type": "input_validation_testing",
                "screenId": sid,
                "activity": act,
                "masvsRef": "MASVS-CODE-4",
                "recommendedChecks": ["input_validation", "pii_storage_after_submit"],
            })
        elif kind == "captcha":
            self.security_opportunities.append({
                "type": "bot_protection_gate",
                "screenId": sid,
                "activity": act,
                "masvsRef": "MASVS-AUTH-1",
                "recommendedChecks": ["manual_verification_required"],
            })
        self.logs.append(f"[crawler] Discovered {sid} ({kind}) pkg={pkg} act={act} interactive={len(interactive)}")
        return node, elements

    def _handle_permission(self, node: ScreenNode, elements: list[UIElement]) -> bool:
        for el in elements:
            if el.clickable and el.text.lower() in _PERMISSION_ALLOW_TEXTS:
                cx, cy = el.center
                self.logs.append(f"[crawler] Safely handling permission dialog '{el.label}' on {node.screen_id}")
                return self.driver.tap(cx, cy)
        return False

    def run(self) -> CrawlReport:
        started = time.monotonic()
        if not self.driver.launch_app(self.app_id):
            return CrawlReport(
                appId=self.app_id,
                driverUsed=self.driver.name,
                crawlStatus="failed",
                testOutcome="failed",
                totalScreensDiscovered=0,
                totalScreensVisited=0,
                interactiveElementsIdentified=0,
                failedInteractions=[{"action": "launch_app", "reason": f"Failed to launch {self.app_id}"}],
                durationSeconds=round(time.monotonic() - started, 2),
            )

        visited_fps: set[str] = set()
        queue: deque[tuple[int, str | None, list[tuple[int, int]]]] = deque([(0, None, [])])
        status: Literal["completed", "partial_auth_wall", "blocked", "failed"] = "completed"

        while queue and len(self.screens) < self.opts.max_screens:
            if self.should_cancel() or (time.monotonic() - started) > self.opts.max_seconds:
                break
            depth, target_fp, _path = queue.popleft()
            node, elements = self._observe(depth)
            if target_fp is not None and node.fingerprint != target_fp:
                self.driver.launch_app(self.app_id)
                for px, py in _path:
                    self.driver.tap(px, py)
                node, elements = self._observe(depth)
            if node.fingerprint in visited_fps:
                continue
            visited_fps.add(node.fingerprint)

            if node.package and node.package != self.app_id and node.package not in _PERMISSION_PACKAGES:
                self.unexplored.append({"screenId": node.screen_id, "reason": f"Left authorised app scope ({node.package})"})
                self.driver.press_back()
                continue

            if node.kind == "permission":
                if self._handle_permission(node, elements):
                    queue.append((depth, None, _path))
                else:
                    self.unexplored.append({"screenId": node.screen_id, "reason": "Permission dialog could not be dismissed safely"})
                continue

            if node.kind in ("login", "otp", "captcha"):
                status = "partial_auth_wall"
                self.auth_barriers.append({"screenId": node.screen_id, "kind": node.kind, "activity": node.activity})
                self.unexplored.append({"screenId": node.screen_id, "reason": f"Paused at {node.kind} barrier (never bypassed)"})
                self.driver.press_back()
                continue

            if depth >= self.opts.max_depth:
                self.unexplored.append({"screenId": node.screen_id, "reason": f"Max crawl depth ({self.opts.max_depth}) reached"})
                continue

            for el in [e for e in elements if e.is_interactive][:10]:
                if len(self.screens) >= self.opts.max_screens or (time.monotonic() - started) > self.opts.max_seconds:
                    break
                allowed, block_reason = check_element_safety(el, node.kind, self.app_id, self.opts.allow_form_submit)
                if not allowed:
                    self.unexplored.append({"screenId": node.screen_id, "element": el.label, "reason": block_reason})
                    continue

                cx, cy = el.center
                tapped = self.driver.tap(cx, cy)
                used_label = el.label
                if not tapped:
                    safe_cands = [
                        {"id": c.element_id, "label": c.label, "resourceId": c.resource_id, "center": c.center}
                        for c in elements
                        if c.element_id != el.element_id
                        and check_element_safety(c, node.kind, self.app_id, self.opts.allow_form_submit)[0]
                    ]
                    healed, heal_reason = healer.heal_mobile_step(el.label, "Tap failed", safe_cands)
                    if healed and self.driver.tap(*healed["center"]):
                        tapped = True
                        cx, cy = healed["center"]
                        used_label = str(healed.get("label") or el.label)
                        self.healed_interactions.append({
                            "screenId": node.screen_id,
                            "original": el.label,
                            "healedTo": used_label,
                            "reason": heal_reason,
                        })
                        self.logs.append(f"[healer] Self-healed '{el.label}' -> '{used_label}' ({heal_reason})")
                if not tapped:
                    self.failed_interactions.append({"screenId": node.screen_id, "element": el.label, "reason": "Tap failed"})
                    continue

                next_node, _next_els = self._observe(depth + 1)
                if next_node.fingerprint != node.fingerprint:
                    self.navigation_paths.append({
                        "from": node.screen_id,
                        "element": el.label,
                        "to": next_node.screen_id,
                        "toKind": next_node.kind,
                    })
                    if next_node.fingerprint not in visited_fps:
                        queue.append((depth + 1, next_node.fingerprint, [*_path, (cx, cy)]))
                    self.driver.press_back()

        test_outcome: Literal["passed", "incomplete", "failed"] = (
            "failed" if self.failed_interactions and len(visited_fps) == 0
            else "incomplete" if (self.auth_barriers or status != "completed")
            else "passed"
        )
        return CrawlReport(
            appId=self.app_id,
            driverUsed=self.driver.name,
            crawlStatus=status,
            testOutcome=test_outcome,
            totalScreensDiscovered=len(self.screens),
            totalScreensVisited=len(visited_fps),
            interactiveElementsIdentified=self.total_interactive,
            screens=[
                {
                    "screenId": s.screen_id,
                    "kind": s.kind,
                    "activity": s.activity,
                    "depth": s.depth,
                    "interactiveCount": s.interactive_count,
                    "screenshot": s.screenshot_name,
                    "labels": s.labels_preview,
                }
                for s in self.screens.values()
            ],
            navigationPaths=self.navigation_paths,
            unexploredScreens=self.unexplored,
            authBarriers=self.auth_barriers,
            failedInteractions=self.failed_interactions,
            healedInteractions=self.healed_interactions,
            visualRegressions=self.visual_regressions,
            securityOpportunities=self.security_opportunities,
            durationSeconds=round(time.monotonic() - started, 2),
        )


# ── Public Entry Point ───────────────────────────────────────────────────────


def run_mobile_crawl(ctx: RunContext, driver: MobileDriver | None = None) -> AdapterOutcome:
    """Run the Mobile Application Crawler for an APK or connected mobile device."""
    opts = MobileCrawlOptions.model_validate(ctx.options or {})
    outcome = lambda status, detail=None, **kw: AdapterOutcome(  # noqa: E731
        status=status, tool="mobile-crawler", tool_version="1.0", detail=detail, **kw
    )

    if ctx.product_root is None or not ctx.product_root.is_dir():
        return outcome("blocked", "No mobile source or package found.")
    if driver is None and (why := platform_blocker(ctx.product_root)):
        return outcome("blocked", why, results=[ResultData(name="Mobile Crawler", status="blocked", description=why)])

    app_id = android_package(ctx.product_root) or str((ctx.discovery or {}).get("appId") or "")
    if not app_id:
        return outcome("blocked", "Android package ID not found.", results=[ResultData(name="Mobile Crawler", status="blocked", description="Could not determine application package ID.")])

    started_proc: subprocess.Popen[bytes] | None = None
    adb_path = _find_sdk_tool("adb")
    emulator_path = _find_sdk_tool("emulator")
    env = _mobile_env(adb_path)
    serial: str | None = None
    boot_logs: list[str] = []

    try:
        if driver is None:
            if not adb_path:
                return outcome("blocked", "Android SDK platform-tools (adb) not found.")
            devices = _connected_adb_devices(adb_path, env)
            serial = devices[0] if devices else None
            if not serial and emulator_path:
                ctx.progress("Booting isolated Android emulator for crawling")
                serial, started_proc = _boot_ephemeral_emulator(adb_path, emulator_path, settings.android_avd_name, env, boot_logs, ctx.should_cancel)
            if not serial:
                return outcome("blocked", "No Android Emulator or ADB device is running.")
            _isolate_network(adb_path, serial, env, boot_logs)
            apk_path = ctx.product_root.parent / "artifact.apk"
            if apk_path.is_file():
                subprocess.run([adb_path, "-s", serial, "install", "-r", str(apk_path)], capture_output=True, timeout=60, env=env)
            driver = AdbUiAutomatorDriver(adb_path, serial, env)

        engine = MobileCrawlerEngine(driver, app_id, opts, ctx.work_dir, ctx.run_id, ctx.secrets, ctx.should_cancel, product_id=ctx.product_id or "")
        report = engine.run()
    finally:
        if started_proc is not None and adb_path and serial:
            subprocess.run([adb_path, "-s", serial, "emu", "kill"], capture_output=True, timeout=15, env=env)
            try:
                started_proc.wait(timeout=10)
            except Exception:
                kill_tree(started_proc)

    artifacts = list(engine.artifacts)
    report_art = evidence.store_text(
        ctx.run_id,
        "mobile-crawl-report.json",
        json.dumps(report.model_dump(by_alias=True), indent=2),
        "report",
        "Mobile Application Crawl Report",
        secrets=ctx.secrets,
    )
    if report_art:
        artifacts.append(report_art)
    log_art = evidence.store_text(
        ctx.run_id,
        "mobile-crawl.log",
        "\n".join([*boot_logs, *engine.logs]),
        "log",
        "Mobile Crawler Log",
        secrets=ctx.secrets,
    )
    if log_art:
        artifacts.append(log_art)

    # Export deterministic Markdown test plan & reusable Maestro CI flow
    md_lines = [
        f"# Mobile Test Plan · {app_id}",
        f"- **Crawl Status:** `{report.crawl_status}` (`{report.test_outcome}`)",
        f"- **Screens:** {report.total_screens_visited}/{report.total_screens_discovered} visited",
        f"- **Navigation Paths:** {len(report.navigation_paths)}",
        "",
        "## Discovered Screens",
        *[f"- `{s['screenId']}` ({s['kind']}) · `{s['activity']}`" for s in report.screens],
        "",
        "## Navigation Flows",
        *[f"- `{p['from']}` --[{p['element']}]--> `{p['to']}` ({p['toKind']})" for p in report.navigation_paths],
    ]
    plan_art = evidence.store_text(ctx.run_id, "mobile-test-plan.md", "\n".join(md_lines), "report", "Mobile Markdown Test Plan", secrets=ctx.secrets)
    if plan_art:
        artifacts.append(plan_art)

    yaml_lines = [f"appId: {app_id}", "---", "- launchApp"]
    for p in report.navigation_paths[:8]:
        elem = str(p.get("element") or "").replace('"', '\\"')
        if elem:
            yaml_lines.append(f'- tapOn: "{elem}"')
            yaml_lines.append("- back")
    maestro_art = evidence.store_text(ctx.run_id, "generated-smoke.maestro.yaml", "\n".join(yaml_lines) + "\n", "config", "Generated Maestro Smoke Flow", secrets=ctx.secrets)
    if maestro_art:
        artifacts.append(maestro_art)

    results = [
        ResultData(
            name="Mobile App Crawl Coverage",
            status="passed" if report.test_outcome == "passed" else "blocked" if report.test_outcome == "incomplete" else "failed",
            description=(
                f"Crawl {report.crawl_status}: discovered {report.total_screens_discovered} screen(s), "
                f"visited {report.total_screens_visited}, identified {report.interactive_elements_identified} interactive element(s), "
                f"mapped {len(report.navigation_paths)} navigation path(s) in {report.duration_seconds}s."
            ),
        )
    ]
    if report.auth_barriers:
        results.append(
            ResultData(
                name="Authentication Barriers Detected",
                status="blocked",
                description=f"Paused at {len(report.auth_barriers)} authentication screen(s): {', '.join(b['kind'] for b in report.auth_barriers)}.",
            )
        )
    if report.failed_interactions:
        results.append(
            ResultData(
                name="Failed UI Interactions",
                status="failed",
                severity="medium",
                description=f"{len(report.failed_interactions)} interaction(s) failed during crawl.",
            )
        )
    if report.visual_regressions:
        results.append(
            ResultData(
                name="Visual Regression Drift",
                status="failed",
                severity="medium",
                description=f"Visual drift exceeded threshold on {len(report.visual_regressions)} screen(s).",
            )
        )

    adapter_status = "completed" if report.crawl_status != "failed" else "error"
    return outcome(
        adapter_status,
        f"Crawled {report.total_screens_visited}/{report.total_screens_discovered} screens ({report.crawl_status})",
        artifacts=artifacts,
        results=results,
        summary=report.model_dump(by_alias=True),
    )
