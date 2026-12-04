import json
from pathlib import Path

from app import readiness
from app.products import discovery, mobile
from app.testing.adapters import mobile_ui_adapter


def _capacitor_project(root: Path) -> Path:
    (root / "android").mkdir(parents=True)
    (root / "android" / "gradlew").write_text("#!/bin/sh")
    (root / "ios" / "App" / "App.xcodeproj").mkdir(parents=True)
    (root / "ios" / "App" / "App.xcodeproj" / "project.pbxproj").write_text("x")
    (root / "src").mkdir()
    (root / "src" / "main.tsx").write_text("export {}")
    (root / "index.html").write_text("<html></html>")
    (root / "capacitor.config.ts").write_text("const c = { appId: 'x.y', webDir: 'build-out' };")
    (root / "package.json").write_text(json.dumps({"scripts": {"build": "vite build"}, "dependencies": {"@capacitor/core": "6", "@ionic/react": "8", "react": "18"}}))
    return root


def test_a_capacitor_project_is_detected_with_its_web_and_native_parts(tmp_path):
    found = discovery.analyze(_capacitor_project(tmp_path))
    assert found["hybrid"] == {
        "framework": "Capacitor", "projectDir": ".", "webDir": "build-out",
        "webBuildCommand": "npm run build", "hasAndroid": True, "hasIos": True,
    }
    assert found["applicationType"] == "mobile-app"
    assert mobile.android_ui_blocker("zip", found) is None  # Android UI tests can run on it


def test_a_plain_web_app_is_not_hybrid(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"react": "18"}}))
    (tmp_path / "index.html").write_text("<html></html>")
    assert discovery.analyze(tmp_path)["hybrid"] is None


def test_readiness_reports_a_missing_tool_with_what_to_do(tmp_path, monkeypatch):
    sdk = tmp_path / "sdk"
    (sdk / "platform-tools").mkdir(parents=True)
    (sdk / "platforms" / "android-34").mkdir(parents=True)
    monkeypatch.setattr(mobile_ui_adapter, "_find_sdk_tool", lambda name: str(sdk / "platform-tools" / "adb") if name == "adb" else None)
    monkeypatch.setattr(mobile_ui_adapter, "_find_maestro", lambda: None)
    tools = {t.id: t for t in readiness.check_build_tools()}
    assert tools["android-platforms"].ok
    assert not tools["android-build-tools"].ok and "SDK manager" in tools["android-build-tools"].detail
    assert not tools["maestro"].ok and "AGNOGUARD_MAESTRO_PATH" in tools["maestro"].detail
    assert not tools["android-emulator"].ok


def test_a_hybrid_app_gets_a_web_sandbox_but_a_plain_mobile_app_does_not():
    from app.sandbox.service import needs_web_server

    assert needs_web_server({"applicationType": "mobile-app", "hybrid": {"framework": "Capacitor"}})
    assert not needs_web_server({"applicationType": "mobile-app"})
    assert not needs_web_server({"applicationType": "mobile-artifact"})
    assert needs_web_server({"applicationType": "full-stack"})


def test_the_web_part_of_a_hybrid_app_builds_without_its_native_projects(tmp_path):
    from app.sandbox import recipe

    root = _capacitor_project(tmp_path)
    (root / "package.json").write_text(json.dumps({"scripts": {"dev": "vite", "build": "vite build"}, "dependencies": {"@capacitor/core": "6", "react": "18"}, "devDependencies": {"vite": "5"}}))
    found = discovery.analyze(root)
    plan = recipe.plan(root, found)
    assert plan.kind == "node" and plan.ignore == ["android", "ios"]
    assert "--host" in plan.dockerfile and plan.note.startswith("Web part of a hybrid app")


def test_a_hybrid_apps_web_ui_is_tested_in_the_browser_when_its_sandbox_runs(monkeypatch):
    from unittest.mock import MagicMock

    from app.testing.adapters import ui_adapter

    went_mobile = MagicMock(return_value="mobile")
    monkeypatch.setattr(mobile_ui_adapter, "run_mobile_ui", went_mobile)
    base = {"applicationType": "mobile-app", "hybrid": {"framework": "Capacitor"}}

    def run(target_url, discovery):
        ctx = MagicMock(discovery=discovery, target_url=target_url, headers={}, options={})
        # Docker is not needed: the browser path stops at its first check.
        monkeypatch.setattr(ui_adapter.docker, "status", lambda: (False, "no docker here"))
        return ui_adapter.UiAdapter().run(ctx)

    assert run("", base) == "mobile"  # no web part running: the emulator path
    went_mobile.reset_mock()
    out = run("http://127.0.0.1:3000", base)
    went_mobile.assert_not_called()
    assert out.status == "blocked" and "no docker here" in out.detail  # it took the browser path
    assert run("http://127.0.0.1:3000", {"applicationType": "mobile-app"}) == "mobile"  # a plain mobile app never does


def test_a_relative_data_dir_means_the_backend_folder(monkeypatch):
    from app.config import BACKEND_DIR, Settings

    monkeypatch.setenv("AGNOGUARD_DATA_DIR", "./data")
    assert Settings().data_dir == (BACKEND_DIR / "data").resolve()
    assert Settings().workspaces_dir.is_absolute()


# ── The UI check of a hybrid app is given the sandbox's web address, never the label "mobile app" ──
def test_only_a_hybrid_apps_ui_check_needs_the_web_address():
    from app.products import mobile

    hybrid = {"applicationType": "mobile-app", "hybrid": {"framework": "Ionic"}}
    plain = {"applicationType": "mobile-app"}
    assert mobile.needs_target(hybrid, "ui") is True
    assert mobile.needs_target(plain, "ui") is False  # a plain mobile app is tested on the emulator
    assert mobile.needs_target(hybrid, "deployment") is False and mobile.needs_target(hybrid, "security") is False


def test_a_label_is_never_opened_as_a_website(monkeypatch):
    from app.testing.adapters import mobile_ui_adapter
    from app.testing.adapters.base import AdapterOutcome, RunContext
    from app.testing.adapters.ui_adapter import UiAdapter

    sent = []
    monkeypatch.setattr(mobile_ui_adapter, "run_mobile_ui", lambda ctx: sent.append(ctx.target_url) or AdapterOutcome("blocked", "maestro", "0"))
    ctx = RunContext(run_id="run_x", target_url="mobile app", options={}, work_dir=Path("."), product_root=None, discovery={"applicationType": "mobile-app", "hybrid": {"framework": "Ionic"}}, should_cancel=lambda: False)
    UiAdapter().run(ctx)
    assert sent == ["mobile app"]  # went to the phone path, did not try to open "mobile app" in a browser


def test_a_hybrid_apps_manual_ui_run_targets_its_sandbox(client):
    from app.db import SessionLocal
    from app.models import Product

    from .conftest import make_zip, mark_built, wait_ready

    files = {
        "enh/package.json": '{"name":"enh","dependencies":{"@capacitor/core":"6.0.0","@ionic/react":"8.0.0","react":"18.2.0"},"devDependencies":{"vite":"5.0.0"},"scripts":{"build":"vite build"}}',
        "enh/capacitor.config.json": '{"appId":"com.example.enh","appName":"Enh","webDir":"dist"}',
        "enh/index.html": "<html></html>",
    }
    r = client.post("/api/v1/products/zip", files={"file": ("enh.zip", make_zip(files), "application/zip")}, data={"name": "hybrid-run", "checks": "ui", "ownerEmail": "o@example.com"})
    pid = r.json()["id"]
    wait_ready(client, pid)
    with SessionLocal() as db:
        assert db.get(Product, pid).discovery.get("hybrid")
    mark_built(pid)
    ui = next(c for c in client.get(f"/api/v1/products/{pid}").json()["capabilities"] if c["key"] == "ui")
    assert ui["status"] == "ready"
    run = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "ui", "options": {"journeys": False}})
    assert run.status_code == 201, run.text
    assert run.json()["targetUrl"] == "http://127.0.0.1:9"  # the sandbox, not "mobile app"
    client.delete(f"/api/v1/products/{pid}")
