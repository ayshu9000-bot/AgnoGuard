"""Tests for Self-Healing Locators, Visual Regression Diffing, CAPTCHA Detection, and CI Script Export."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from app.testing import evidence, visual_diff
from app.testing.adapters import ui_healer
from app.testing.adapters.mobile_crawler import classify_screen, parse_uiautomator_xml


def _make_png(rgba: bytes, width: int = 2, height: int = 2) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    rows = b"".join(b"\x00" + rgba * width for _ in range(height))
    idat = zlib.compress(rows)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def test_self_healing_picks_safe_fuzzy_replacement(monkeypatch) -> None:
    monkeypatch.setattr("app.ai_settings.get_api_key", lambda: None)
    safe_candidates = [
        {"id": "el_1", "label": "Account Settings", "resourceId": "btn_settings", "center": (100, 200)},
        {"id": "el_2", "label": "About", "resourceId": "btn_about", "center": (100, 300)},
    ]
    healed, reason = ui_healer.heal_mobile_step("Settings", "Tap failed", safe_candidates)
    assert healed is not None
    assert healed["id"] == "el_1"
    assert reason is not None


def test_visual_diff_baseline_and_drift(tmp_path: Path) -> None:
    shot_a = tmp_path / "a.png"
    shot_b = tmp_path / "b.png"
    shot_a.write_bytes(_make_png(b"\xff\x00\x00\xff"))
    shot_b.write_bytes(_make_png(b"\x00\xff\x00\xff"))

    r1 = visual_diff.compare_with_baseline("prd_visualtest01", "home_main", shot_a)
    assert r1["status"] == "baseline_created"

    r2 = visual_diff.compare_with_baseline("prd_visualtest01", "home_main", shot_a)
    assert r2["status"] == "unchanged"
    assert r2["driftPercent"] == 0.0

    r3 = visual_diff.compare_with_baseline("prd_visualtest01", "home_main", shot_b)
    assert r3["status"] == "drift_detected"
    assert r3["driftPercent"] > 5.0


def test_mobile_classifier_detects_captcha() -> None:
    xml = '<hierarchy><node text="Please verify you are human (reCAPTCHA)" resource-id="captcha_box" class="android.widget.TextView" package="com.demo.shop" bounds="[0,0][200,100]" clickable="false" enabled="true" /></hierarchy>'
    els = parse_uiautomator_xml(xml)
    assert classify_screen(els, "com.demo.shop", ".CaptchaActivity") == "captcha"


def test_mobile_crawler_exports_markdown_plan_and_maestro_yaml(tmp_path: Path) -> None:
    # Run the existing sample APK crawler test and confirm CI export artifacts exist
    from tests.test_mobile_crawler import FakeMobileDriver, _build_sample_apk
    from app.testing.adapters.base import RunContext
    from app.testing.adapters.mobile_crawler import run_mobile_crawl

    root, disc = _build_sample_apk(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    ctx = RunContext(
        run_id="run_0011223344bb",
        target_url="mobile app",
        options={"maxScreens": 15, "maxDepth": 4},
        work_dir=work,
        product_root=root,
        discovery=disc,
        should_cancel=lambda: False,
    )
    out = run_mobile_crawl(ctx, driver=FakeMobileDriver())
    names = {a["name"] for a in out.artifacts}
    assert "mobile-test-plan.md" in names
    assert "generated-smoke.maestro.yaml" in names

    yaml_path = evidence.artifact_path(ctx.run_id, "generated-smoke.maestro.yaml")
    assert yaml_path is not None
    yaml_text = yaml_path.read_text(encoding="utf-8")
    assert "appId: com.demo.shop" in yaml_text
    assert "- launchApp" in yaml_text
