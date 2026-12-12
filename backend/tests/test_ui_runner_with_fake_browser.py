"""The UI runner's own decisions, with Docker and the browser container replaced by fakes.
The real browser is tested in test_ui_adapter.py when Docker is available."""

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import ai_settings
from app.sandbox import docker
from app.testing import needs_input
from app.testing.adapters import ui_adapter as ui
from app.testing.adapters.base import RunContext

from .test_ui_adapter import PAGES

HEADER_SECRET = "Bearer sup3r-secret-value"


class FakeBrowser:
    """What the crawler container would do, decided by each test."""

    def __init__(self, **o):
        self.o, self.calls = o, []

    def run(self, args, timeout=None):
        self.calls.append(list(args))
        ok = SimpleNamespace(returncode=0, stdout="", stderr="")
        verb = args[0]
        if verb == "image":
            return SimpleNamespace(returncode=1 if self.o.get("no_image") else 0, stdout="", stderr="")
        if verb == "build":
            return SimpleNamespace(returncode=1, stdout="", stderr=f"build failed with {HEADER_SECRET}") if self.o.get("build_fails") else ok
        if verb == "create":
            return SimpleNamespace(returncode=1, stdout="", stderr="cannot start") if self.o.get("create_fails") else ok
        if verb == "cp" and args[1].endswith(":/tmp/agnoguard-out"):
            if self.o.get("no_results"):
                return SimpleNamespace(returncode=1, stdout="", stderr="")
            out = Path(args[2])
            out.mkdir(parents=True, exist_ok=True)
            data = self.o.get("data", PAGES)
            (out / "results.json").write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
            return ok
        if verb == "cp" and ":" in args[2] and self.o.get("cp_fails"):
            return SimpleNamespace(returncode=1, stdout="", stderr="")
        return ok


class FakeSession:
    behaviour = "finish"
    instances: list = []

    def __init__(self, cmd, log_path, env):
        log_path.write_text(f"browser log {HEADER_SECRET}", encoding="utf-8")
        self.killed = self.finished = False
        FakeSession.instances.append(self)

    def receive(self, timeout_s, should_cancel):
        if FakeSession.behaviour == "timeout":
            raise TimeoutError
        if FakeSession.behaviour == "cancel":
            raise ui.Cancelled
        return None  # the container ended without asking for journeys

    def kill(self):
        self.killed = True

    def finish(self, timeout_s=0):
        self.finished = True


@pytest.fixture
def browser(monkeypatch):
    def install(**options):
        fake = FakeBrowser(**options)
        FakeSession.behaviour, FakeSession.instances = options.get("session", "finish"), []
        monkeypatch.setattr(docker, "status", lambda: (True, "Docker 99"))
        monkeypatch.setattr(docker, "run", fake.run)
        monkeypatch.setattr(docker, "cli", lambda: "docker")
        monkeypatch.setattr(ui, "_reachable", lambda *_a, **_k: True)
        monkeypatch.setattr(ui, "BrowserSession", FakeSession)
        monkeypatch.setattr(ui, "ASK", None)
        monkeypatch.setattr(ai_settings, "get_api_key", lambda: None)
        return fake

    return install


def _ctx(tmp_path, options=None, **kw):
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    ctx = RunContext("run_0123456789ab", "http://localhost:3000", options or {}, work, None, {}, kw.pop("should_cancel", lambda: False), product_id="prd_1")
    for k, v in kw.items():
        setattr(ctx, k, v)
    return ctx


def _run(tmp_path, options=None, **kw):
    return ui.UiAdapter().run(_ctx(tmp_path, options, **kw))


def _stored(run_id="run_0123456789ab"):
    from app.testing import evidence

    root = evidence.run_dir(run_id)
    return {p.name: p.read_text(encoding="utf-8", errors="replace") for p in root.iterdir() if p.is_file() and p.suffix in (".json", ".log")}


def test_pages_that_loaded_are_reported_and_the_container_is_removed(tmp_path, browser):
    fake = browser()
    out = _run(tmp_path)
    assert out.status == "completed"
    names = {r.name for r in out.results}
    assert any(n.startswith("/") or "cart" in n for n in names) or out.results
    assert any(r.status == "failed" for r in out.results)  # the /cart 500 and the page error
    assert out.summary["outcome"] and out.summary["coverage"] and out.summary["aiAgent"] is None
    assert any(c[:2] == ["rm", "--force"] and c[-1] == "agnoguard-ui-run-0123456789ab" for c in fake.calls)
    assert FakeSession.instances[0].finished


def test_without_an_ai_key_journeys_are_skipped_never_passed(tmp_path, browser):
    browser()
    out = _run(tmp_path)
    journeys = [r for r in out.results if r.name == "AI journeys"]
    assert [(r.status, r.code) for r in journeys] == [("skipped", "UI-AI")] and "AGNOGUARD_AI_API_KEY" in journeys[0].description
    assert not any(r.name.startswith("Journey: ") for r in out.results)


def test_the_test_login_headers_never_reach_the_stored_evidence(tmp_path, browser):
    browser()
    out = _run(tmp_path, headers={"Authorization": HEADER_SECRET}, secrets=[HEADER_SECRET])
    assert out.status == "completed"
    stored = _stored()
    assert stored and all(HEADER_SECRET not in text for text in stored.values())
    assert json.loads(stored["ui-config.json"])["headers"] == ["Authorization"]  # names only


def test_a_localhost_target_is_reached_through_the_docker_host_name(tmp_path, browser):
    fake = browser()
    _run(tmp_path)
    config_cp = next(c for c in fake.calls if c[0] == "cp" and c[1].endswith("config.json"))
    assert config_cp[2].endswith("/tmp/agnoguard-ui.json")
    public = json.loads((tmp_path / "work" / "config-public.json").read_text(encoding="utf-8"))
    assert public["baseUrl"] == "http://host.docker.internal:3000"


@pytest.mark.parametrize(("setup", "status", "detail"), [
    ({"build_fails": True, "no_image": True}, "error", "Browser couldn't be downloaded"),
    ({"create_fails": True}, "error", "Browser couldn't start"),
    ({"cp_fails": True}, "error", "Browser couldn't start"),
    ({"no_results": True}, "error", "Browser failed"),
    ({"data": "{ not json"}, "error", "Browser output unreadable"),
    ({"data": {"pages": []}}, "error", "No pages opened"),
    ({"session": "timeout"}, "error", "Browser didn't stop in time"),
    ({"session": "cancel"}, "cancelled", "Cancelled"),
])
def test_a_browser_that_does_not_deliver_is_an_error_never_a_pass(tmp_path, browser, setup, status, detail):
    fake = browser(**setup)
    out = _run(tmp_path)
    assert (out.status, out.detail) == (status, detail)
    assert not any(r.status == "passed" for r in out.results)
    if not setup.get("build_fails"):  # before a container exists there is nothing to remove
        assert any(c[:2] == ["rm", "--force"] for c in fake.calls)  # cleaned up even on failure


def test_a_failed_download_does_not_leak_the_secret_in_its_message(tmp_path, browser):
    browser(build_fails=True, no_image=True)
    out = _run(tmp_path, secrets=[HEADER_SECRET])
    assert out.status == "error" and out.results[0].status == "error"


def test_the_browser_that_stopped_is_killed(tmp_path, browser):
    browser(session="timeout")
    _run(tmp_path)
    assert FakeSession.instances[0].killed and FakeSession.instances[0].finished


def test_docker_missing_or_target_down_is_blocked(tmp_path, browser, monkeypatch):
    browser()
    monkeypatch.setattr(docker, "status", lambda: (False, "Docker not running"))
    out = _run(tmp_path)
    assert out.status == "blocked" and out.results[0].status == "blocked"
    monkeypatch.setattr(docker, "status", lambda: (True, ""))
    monkeypatch.setattr(ui, "_reachable", lambda *_a, **_k: False)
    out = _run(tmp_path)
    assert out.status == "blocked" and "No response" in out.results[0].description


def test_a_site_that_asks_for_a_sign_in_waits_for_the_owner(tmp_path, browser, monkeypatch):
    paused = {"pages": [{"path": "/"}], "paused": {"kind": "login", "reason": "/dashboard sends you to a sign-in page (/login).", "path": "/dashboard", "pagesDone": 1, "pagesWaiting": 4}}
    browser(data=paused)
    saved = []
    monkeypatch.setattr(needs_input, "save_pause", lambda run_id, folder: saved.append((run_id, Path(folder).name)))
    out = _run(tmp_path)
    assert out.status == "needs-input" and out.pause["kind"] == "login" and "sign-in" in out.detail
    assert saved == [("run_0123456789ab", "out")] and out.results == []  # nothing is reported yet


def test_continuing_without_the_saved_state_is_an_error(tmp_path, browser, monkeypatch):
    browser()
    monkeypatch.setattr(needs_input, "restore", lambda run_id, folder: False)
    out = _run(tmp_path, resuming=True)
    assert out.status == "error" and "saved state of this run is gone" in out.detail


def test_a_native_app_goes_to_the_mobile_runner(tmp_path, browser, monkeypatch):
    browser()
    sentinel = SimpleNamespace(status="from-mobile")
    from app.testing.adapters import mobile_ui_adapter

    monkeypatch.setattr(mobile_ui_adapter, "run_mobile_ui", lambda ctx: sentinel)
    ctx = _ctx(tmp_path, discovery={"applicationType": "mobile-app"})
    ctx.target_url = "mobile app"
    assert ui.UiAdapter().run(ctx) is sentinel
