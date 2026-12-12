"""Real browser, real Docker: a single-page app with an email sign-in. Skipped when Docker or the browser image
is not available. Covers: the sign-in screen is recognised and the run waits, a wrong password asks again, the
password hidden behind a toggle is found, Google-only sign-in is its own case, safe clicks open the screens behind
buttons, and the dangerous controls are never touched."""

import tempfile
from pathlib import Path

import pytest

from app.sandbox import docker
from app.testing.adapters.base import RunContext
from app.testing.adapters.ui_adapter import UiAdapter

from .targets import spa_site


def _browser_ready() -> bool:
    try:
        ok, _ = docker.status()
        return bool(ok) and docker.run(["image", "inspect", docker.BROWSER_IMAGE], timeout=30).returncode == 0
    except Exception:  # noqa: BLE001 - any trouble means "not available here"
        return False


pytestmark = pytest.mark.skipif(not _browser_ready(), reason="Docker and the pinned browser image are needed")
LOGIN = {"username": spa_site.EMAIL, "password": spa_site.PASSWORD}


@pytest.fixture(scope="module")
def site():
    server, port, hits = spa_site.serve()
    yield port, hits
    server.shutdown()


def _ctx(port, run_id, start="/", **kw):
    options = {"journeys": False, "maxPages": 10, "maxDepth": 2, "maxSeconds": 90, "startPath": start}
    return RunContext(run_id=run_id, target_url=f"http://localhost:{port}", options=options, work_dir=Path(tempfile.mkdtemp(prefix="ag-spa-")), product_root=None,
                      discovery={"applicationType": "web-app"}, should_cancel=lambda: False, **kw)  # fmt: skip


def test_the_single_page_sign_in_waits_asks_again_and_then_continues(site):
    port, _ = site
    ui = UiAdapter()
    first = ui.run(_ctx(port, "run_a1a1a1a1a1a1"))
    assert first.status == "needs-input" and first.pause["kind"] == "login" and "sign-in screen" in first.pause["reason"]
    wrong = ui.run(_ctx(port, "run_a1a1a1a1a1a1", resuming=True, login={**LOGIN, "password": "nope-nope"}))
    assert wrong.status == "needs-input" and wrong.pause["stage"] == "sign-in"
    right = ui.run(_ctx(port, "run_a1a1a1a1a1a1", resuming=True, login=LOGIN))  # the password form is behind "Use password instead"
    assert right.status == "completed" and any(r.name == "Login" and r.status == "passed" for r in right.results)


def test_a_google_only_sign_in_is_its_own_case_with_nothing_to_type(site):
    port, _ = site
    out = UiAdapter().run(_ctx(port, "run_b2b2b2b2b2b2", start="/social"))
    assert out.status == "needs-input" and out.pause["kind"] == "social-login" and out.pause["fields"] == []


def test_safe_clicks_open_the_screens_behind_buttons_and_dangerous_controls_are_never_touched(site):
    port, hits = site
    out = UiAdapter().run(_ctx(port, "run_c3c3c3c3c3c3", login=LOGIN))
    assert out.status == "completed"
    names = [r.name for r in out.results]
    for screen in ("Orders", "Reports", "Settings", "Order 1"):  # "Order 1" is two clicks deep
        assert any(screen in n for n in names), (screen, names)
    assert hits == [], f"dangerous controls were touched: {hits}"
    left = {x["text"] for x in out.summary["coverage"]["explore"]["leftAlone"]}
    assert {"Log out", "Delete account", "Save note", "Partner site"} <= left
    assert (out.summary["outcome"], out.summary["outcomeLabel"]) == ("passed", "Passed")


def test_one_screen_with_buttons_nobody_opened_is_never_a_pass(site):
    port, _ = site
    ctx = _ctx(port, "run_d4d4d4d4d4d4", login=LOGIN)
    ctx.options["explore"] = False  # the old behaviour: only links are followed
    out = UiAdapter().run(ctx)
    assert out.summary["outcome"] == "partial" and out.summary["outcomeLabel"] == "Partially tested"
    assert [g["code"] for g in out.summary["coverage"]["gaps"]] == ["only-first-screen"]
