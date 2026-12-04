"""Tests and validation for AgnoGuard's standalone Mobile Application Crawler."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from app.products.discovery import analyze
from app.products.intake import safe_extract_zip, validate_mobile_artifact
from app.testing import evidence
from app.testing.adapters.base import RunContext
from app.testing.adapters.mobile_crawler import (
    CrawlReport,
    classify_screen,
    parse_uiautomator_xml,
    run_mobile_crawl,
)

_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00"
    b"\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _xml(nodes: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><hierarchy rotation="0">{nodes}</hierarchy>'


def _node(
    *,
    text: str = "",
    desc: str = "",
    rid: str = "",
    cls: str = "android.widget.Button",
    pkg: str = "com.demo.shop",
    bounds: str = "[10,10][200,80]",
    clickable: bool = True,
    password: bool = False,
) -> str:
    return (
        f'<node text="{text}" content-desc="{desc}" resource-id="{rid}" '
        f'class="{cls}" package="{pkg}" bounds="{bounds}" '
        f'clickable="{str(clickable).lower()}" enabled="true" '
        f'scrollable="false" password="{str(password).lower()}" />'
    )


class FakeMobileDriver:
    """Scripted MobileDriver simulating a multi-screen Android app."""

    name = "fake-adb+uiautomator"

    def __init__(self, fail_tap_on: tuple[int, int] | None = None):
        self.stack: list[str] = ["permission"]
        self.launched = False
        self.fail_tap_on = fail_tap_on
        self.tapped_coords: list[tuple[int, int]] = []

        self.screens_xml: dict[str, tuple[str, str, str]] = {
            "permission": (
                "com.android.permissioncontroller",
                ".PermissionActivity",
                _xml(
                    _node(
                        text="Allow DemoShop to access location?",
                        pkg="com.android.permissioncontroller",
                        cls="android.widget.TextView",
                        clickable=False,
                    )
                    + _node(
                        text="While using the app",
                        pkg="com.android.permissioncontroller",
                        bounds="[100,900][400,980]",
                    )
                ),
            ),
            "home": (
                "com.demo.shop",
                ".MainActivity",
                _xml(
                    _node(text="Open Menu", desc="navigation menu", cls="androidx.drawerlayout.widget.DrawerLayout", bounds="[10,20][90,100]")
                    + _node(text="Settings", bounds="[100,200][300,280]")
                    + _node(text="Profile Form", bounds="[100,320][300,400]")
                    + _node(text="Member Portal", bounds="[100,440][300,520]")
                    + _node(text="Delete Account", bounds="[100,560][300,640]")
                    + _node(text="Broken Action", bounds="[100,680][300,760]")
                ),
            ),
            "drawer": (
                "com.demo.shop",
                ".DrawerActivity",
                _xml(
                    _node(text="Navigation Menu", cls="androidx.drawerlayout.widget.DrawerLayout", bounds="[0,0][400,800]", clickable=False)
                    + _node(text="Catalog", bounds="[20,120][260,180]")
                ),
            ),
            "settings": (
                "com.demo.shop",
                ".SettingsActivity",
                _xml(
                    _node(text="Settings", cls="android.widget.TextView", clickable=False)
                    + _node(text="Notifications", bounds="[20,200][300,260]")
                ),
            ),
            "form": (
                "com.demo.shop",
                ".ProfileFormActivity",
                _xml(
                    _node(text="Full Name", cls="android.widget.EditText", bounds="[20,100][300,160]", clickable=True)
                    + _node(text="Email", cls="android.widget.EditText", bounds="[20,180][300,240]", clickable=True)
                    + _node(text="Submit", bounds="[20,300][200,360]", clickable=True)
                ),
            ),
            "login": (
                "com.demo.shop",
                ".LoginActivity",
                _xml(
                    _node(text="Sign In", cls="android.widget.TextView", clickable=False)
                    + _node(text="Password", cls="android.widget.EditText", password=True, bounds="[20,200][300,260]")
                ),
            ),
            "catalog": (
                "com.demo.shop",
                ".CatalogActivity",
                _xml(_node(text="Featured Items", cls="android.widget.TextView", clickable=False)),
            ),
            "notifications": (
                "com.demo.shop",
                ".NotificationSettingsActivity",
                _xml(_node(text="Push Alerts", cls="android.widget.TextView", clickable=False)),
            ),
        }

    def launch_app(self, app_id: str) -> bool:
        if self.launched and "permission" not in self.stack:
            self.stack = ["home"]
        self.launched = True
        return True

    def current_package_and_activity(self) -> tuple[str, str]:
        pkg, act, _ = self.screens_xml[self.stack[-1]]
        return pkg, act

    def dump_hierarchy_xml(self) -> str:
        return self.screens_xml[self.stack[-1]][2]

    def tap(self, x: int, y: int) -> bool:
        self.tapped_coords.append((x, y))
        if self.fail_tap_on == (x, y):
            return False
        cur = self.stack[-1]
        if cur == "permission" and (x, y) == (250, 940):
            self.stack = ["home"]
            return True
        if cur == "home":
            if (x, y) == (50, 60):
                self.stack.append("drawer")
            elif (x, y) == (200, 240):
                self.stack.append("settings")
            elif (x, y) == (200, 360):
                self.stack.append("form")
            elif (x, y) == (200, 480):
                self.stack.append("login")
        elif cur == "drawer" and (x, y) == (140, 150):
            self.stack.append("catalog")
        elif cur == "settings" and (x, y) == (160, 230):
            self.stack.append("notifications")
        return True

    def press_back(self) -> bool:
        if len(self.stack) > 1:
            self.stack.pop()
        return True

    def capture_screenshot(self, dest: Path) -> bool:
        dest.write_bytes(_PNG_1X1)
        return True


def _build_sample_apk(tmp_path: Path) -> tuple[Path, dict]:
    apk = tmp_path / "sample-shop.apk"
    with zipfile.ZipFile(apk, "w") as zf:
        zf.writestr(
            "AndroidManifest.xml",
            '<manifest package="com.demo.shop"><application android:label="DemoShop" /></manifest>',
        )
        zf.writestr("classes.dex", b"dex\n035\x00")
    validate_mobile_artifact(apk, "apk")
    root = safe_extract_zip(apk, tmp_path / "source")
    disc = analyze(root)
    return root, disc


def test_mobile_crawler_discovers_screens_enforces_safety_and_reports_coverage(tmp_path: Path) -> None:
    root, disc = _build_sample_apk(tmp_path)
    work = tmp_path / "work"
    work.mkdir()

    ctx = RunContext(
        run_id="run_0011223344aa",
        target_url="mobile app",
        options={"maxScreens": 15, "maxDepth": 4, "allowFormSubmit": False},
        work_dir=work,
        product_root=root,
        discovery=disc,
        should_cancel=lambda: False,
    )
    # Center of "Broken Action" [100,680][300,760] is (200, 720)
    driver = FakeMobileDriver(fail_tap_on=(200, 720))
    outcome = run_mobile_crawl(ctx, driver=driver)

    assert driver.launched is True
    assert outcome.tool == "mobile-crawler"
    assert outcome.status == "completed"

    report = CrawlReport.model_validate(outcome.summary)
    kinds = {s["kind"] for s in report.screens}

    # 1. Permission screen handled safely & home/drawer/settings/form/login discovered
    assert "permission" in kinds
    assert "home" in kinds
    assert "settings" in kinds
    assert "form" in kinds
    assert "login" in kinds

    # 2. Navigation paths recorded
    assert len(report.navigation_paths) >= 3
    assert any(p["element"] == "Settings" for p in report.navigation_paths)

    # 3. Destructive "Delete Account" (200, 600) was NEVER tapped
    assert (200, 600) not in driver.tapped_coords
    assert any(u.get("element") == "Delete Account" and "safety policy" in u.get("reason", "") for u in report.unexplored_screens)

    # 4. Form submission "Submit" blocked without approval
    assert any(u.get("element") == "Submit" and "approval" in u.get("reason", "") for u in report.unexplored_screens)

    # 5. Login wall detected and paused branch exploration
    assert len(report.auth_barriers) == 1
    assert report.auth_barriers[0]["kind"] == "login"
    assert report.crawl_status == "partial_auth_wall"
    assert report.test_outcome == "incomplete"

    # 6. Failed interaction recorded accurately
    assert len(report.failed_interactions) == 1
    assert report.failed_interactions[0]["element"] == "Broken Action"

    # 7. Coverage report & screenshots stored as artifacts
    artifact_names = {a["name"] for a in outcome.artifacts}
    assert "mobile-crawl-report.json" in artifact_names
    assert "mobile-crawl.log" in artifact_names
    assert any(n.startswith("crawl-scr_") and n.endswith(".png") for n in artifact_names)
    report_path = evidence.artifact_path(ctx.run_id, "mobile-crawl-report.json")
    assert report_path is not None and report_path.is_file()
    saved_report = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved_report["totalScreensDiscovered"] == report.total_screens_discovered


def test_screen_classifier_detects_otp_and_error() -> None:
    otp_els = parse_uiautomator_xml(_xml(_node(text="Enter 6-digit OTP verification code", bounds="[10,10][300,80]")))
    assert classify_screen(otp_els, "com.demo.shop", ".OtpActivity") == "otp"

    err_els = parse_uiautomator_xml(_xml(_node(text="Something went wrong. Try again.", bounds="[10,10][300,80]")))
    assert classify_screen(err_els, "com.demo.shop", ".ErrorActivity") == "error"
