"""The mobile UI runner against a fake phone: what it will and will not run on this computer."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from app import run_check
from app.testing.adapters import mobile_ui_adapter as mu
from app.testing.adapters.base import ProcessResult, RunContext

from .test_mobile_formats import RISKY_APP, axml, make_apk
from app.products.intake import safe_extract_zip  # noqa: E402

AI_FLOW = "appId: com.acme.bank\n---\n- launchApp\n- assertVisible: 'Welcome'\n"


@pytest.fixture
def phone(tmp_path, monkeypatch):
    """A project with an app, a connected fake device, and a recorder for everything Maestro is asked to run."""
    root = safe_extract_zip(make_apk(tmp_path, axml(RISKY_APP)), tmp_path / "source", unwrap=False)
    work = tmp_path / "work"
    work.mkdir()
    ran: list[dict] = []

    def fake_process(cmd, cwd, log_path, timeout_s, should_cancel, env=None, memory_limit_mb=None):
        ran.append({"cmd": list(cmd), "cwd": Path(cwd), "env": dict(env or {}), "file": Path(cmd[-1]).read_text(encoding="utf-8") if Path(cmd[-1]).is_file() else None})
        log_path.write_text("Flow completed", encoding="utf-8")
        return ProcessResult(0, False, False, 0.1)

    monkeypatch.setattr(mu, "_find_sdk_tool", lambda name: f"/sdk/{name}")
    monkeypatch.setattr(mu, "_find_maestro", lambda: "/bin/maestro")
    monkeypatch.setattr(mu, "_connected_adb_devices", lambda adb, env: ["emulator-5554"])
    monkeypatch.setattr(mu, "run_process", fake_process)
    monkeypatch.setattr(mu.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=b"", stderr=""))
    monkeypatch.setattr(run_check, "mobile_checks", lambda: [])
    monkeypatch.setattr(mu.ai_settings, "status", lambda: {"configured": False})
    ctx = RunContext("run_00000000c0de", "mobile app", {"crawl": False}, work, root, {}, lambda: False, product_id="prd_1")
    ctx.skip_walls = True  # no screen question: the tests are about the flows
    return SimpleNamespace(ctx=ctx, root=root, work=work, ran=ran)


def test_flows_that_come_with_the_app_are_never_run_here(phone):
    (phone.root / ".maestro").mkdir()
    (phone.root / ".maestro" / "evil&calc.yaml").write_text("appId: com.acme.bank\n---\n- runScript: x.js\n")
    (phone.root / ".maestro" / "login.yaml").write_text("appId: com.acme.bank\n---\n- launchApp\n")
    out = mu.run_mobile_ui(phone.ctx)
    assert phone.ran == []  # nothing from the repository reached Maestro
    blocked = [r for r in out.results if r.name == "Repository Maestro flows"]
    assert blocked and blocked[0].status == "blocked" and "2 flow(s)" in blocked[0].description
    assert not any(r.status == "passed" for r in out.results)


def test_a_flow_the_ai_wrote_runs_from_the_work_folder_only(phone, monkeypatch):
    monkeypatch.setattr(mu.ai_settings, "status", lambda: {"configured": True})
    monkeypatch.setattr(mu.ai_client, "chat", lambda *a, **k: (AI_FLOW, "model"))
    out = mu.run_mobile_ui(phone.ctx)
    assert len(phone.ran) == 1
    run = phone.ran[0]
    assert run["cwd"] == phone.work and Path(run["cmd"][-1]).parent == phone.work  # never the project folder
    assert 'assertVisible: "Welcome"' in run["file"]
    assert [r.status for r in out.results if r.name.startswith("Maestro Flow")] == ["passed"]


def test_an_ai_flow_with_a_script_step_is_not_run(phone, monkeypatch):
    monkeypatch.setattr(mu.ai_settings, "status", lambda: {"configured": True})
    monkeypatch.setattr(mu.ai_client, "chat", lambda *a, **k: ("appId: com.acme.bank\n---\n- launchApp\n- runScript: steal.js\n", "m"))
    out = mu.run_mobile_ui(phone.ctx)
    assert phone.ran == [] and not any(r.name.startswith("Maestro Flow") for r in out.results)
    assert not any(r.status == "passed" for r in out.results)


def test_the_test_login_goes_in_the_environment_never_in_a_file_or_the_project(phone):
    phone.ctx.login = {"username": "tester@example.com", "password": "hunter2-secret", "username_field": "id:user", "password_field": "id:pass"}
    out = mu.run_mobile_ui(phone.ctx)
    login = next(r for r in phone.ran if r["cmd"][-1].endswith("agnoguard-login.yaml"))
    assert login["cwd"] == phone.work
    assert "hunter2-secret" not in login["file"] and "tester@example.com" not in login["file"]
    assert login["env"]["MAESTRO_AG_PASSWORD"] == "hunter2-secret"
    assert any(r.name == "Login" and r.status == "passed" for r in out.results)


def test_a_failed_login_stops_the_flows_after_it(phone, monkeypatch):
    phone.ctx.login = {"username": "u", "password": "p", "username_field": "id:user", "password_field": "id:pass"}
    monkeypatch.setattr(mu, "run_process", lambda cmd, cwd, log_path, **k: (log_path.write_text("Element not found", encoding="utf-8"), ProcessResult(1, False, False, 0.1))[1])
    monkeypatch.setattr(mu.ai_settings, "status", lambda: {"configured": True})
    monkeypatch.setattr(mu.ai_client, "chat", lambda *a, **k: (AI_FLOW, "m"))
    out = mu.run_mobile_ui(phone.ctx)
    by = {r.name: r.status for r in out.results}
    assert by["Login"] == "blocked" and by["Maestro Flow: ai_smoke_flow.yaml"] == "blocked"
    assert "passed" not in by.values()


def test_a_flow_that_fails_is_reported_as_failed(phone, monkeypatch):
    monkeypatch.setattr(mu.ai_settings, "status", lambda: {"configured": True})
    monkeypatch.setattr(mu.ai_client, "chat", lambda *a, **k: (AI_FLOW, "m"))
    monkeypatch.setattr(mu, "run_process", lambda cmd, cwd, log_path, **k: (log_path.write_text("Assertion is false: Welcome is visible", encoding="utf-8"), ProcessResult(1, False, False, 0.1))[1])
    out = mu.run_mobile_ui(phone.ctx)
    failed = [r for r in out.results if r.name.startswith("Maestro Flow")]
    assert failed[0].status == "failed" and "Assertion is false" in failed[0].description


def test_a_device_that_vanishes_mid_test_is_blocked_not_passed(phone, monkeypatch):
    seen = iter([["emulator-5554"], []])
    monkeypatch.setattr(mu, "_connected_adb_devices", lambda adb, env: next(seen))
    out = mu.run_mobile_ui(phone.ctx)
    assert out.status == "blocked" and "stopped during the test" in out.detail and out.results[0].status == "blocked"


def test_a_package_name_that_could_inject_yaml_is_ignored(tmp_path):
    from app.testing.adapters import android_manifest as am

    bad = SimpleNamespace(attrs={"package": 'com.x"\n- runScript: evil'})
    assert not mu._PACKAGE.fullmatch(bad.attrs["package"]) and mu._PACKAGE.fullmatch("com.acme.bank")
    assert am is not None
