"""UI testing: options, result rules, screenshots and the browser container's limits."""

import json
import os
import struct
import time
import zlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.sandbox import docker
from app.testing.adapters.ui_adapter import UiTestOptions, _store_screenshots, browser_url, to_results


def _png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + chunk(b"IEND", b"")


def test_options_and_limits():
    o = UiTestOptions.model_validate({})
    assert (o.max_pages, o.max_depth, o.max_seconds, o.start_path) == (15, 3, 180, "/")
    for bad in ({"maxPages": 51}, {"maxSeconds": 601}, {"maxDepth": 6}, {"startPath": "http://evil"}, {"startPath": "//evil"}):
        with pytest.raises(ValidationError):
            UiTestOptions.model_validate(bad)


def test_live_localhost_is_reached_through_docker_desktop():
    assert browser_url("http://localhost:3000") == "http://host.docker.internal:3000"
    assert browser_url("http://127.0.0.1:8080/app") == "http://host.docker.internal:8080/app"
    assert browser_url("https://staging.example.com") == "https://staging.example.com"


def test_browser_container_is_locked_down():
    args = docker.browser_args("agnoguard-ui-x", "prd_1", "agnoguard-prd_1-mysql")
    joined = " ".join(args)
    assert "--cap-drop ALL" in joined and "--cap-add" not in joined
    assert "--security-opt no-new-privileges" in joined and "--user pwuser" in joined
    assert "--network container:agnoguard-prd_1-mysql" in joined
    assert not any(a in args for a in ("--volume", "-v", "--mount", "--privileged", "--publish"))
    assert docker.BROWSER_IMAGE in args and "latest" not in docker.BROWSER_IMAGE  # pinned
    assert "--network" not in docker.browser_args("n", "p", None)
    # The base image is pinned by digest and the Python package matches its browsers.
    assert "@sha256:" in docker.BROWSER_BASE and f"playwright=={docker.PLAYWRIGHT_VERSION}" in docker.BROWSER_DOCKERFILE
    assert docker.PLAYWRIGHT_VERSION in docker.BROWSER_BASE


PAGES = {
    "pages": [
        {"path": "/", "status": 200, "title": "Shop", "loadMs": 120, "links": 4, "forms": 1, "screenshot": "shot-01.png",
         "consoleErrors": [], "pageErrors": [], "failedRequests": [{"url": "https://cdn.other/x.js", "error": "net::ERR", "sameOrigin": False}]},
        {"path": "/cart", "status": 500, "loadMs": 40, "linkedFrom": "/", "screenshot": "shot-02.png", "consoleErrors": [], "pageErrors": [], "failedRequests": []},
        {"path": "/product", "status": 200, "loadMs": 90, "screenshot": "shot-03.png",
         "consoleErrors": ["Failed to load resource"], "pageErrors": ["TypeError: x is undefined"],
         "failedRequests": [{"url": "http://localhost/api/price", "status": 404, "sameOrigin": True}]},
        {"path": "/gone", "error": "net::ERR_CONNECTION_REFUSED", "loadMs": 5, "consoleErrors": [], "pageErrors": [], "failedRequests": []},
    ],
    "skipped": {"external": 3, "stateful": ["/logout"], "files": 1, "overLimit": 7},
    "stoppedBy": "maxPages",
}


def test_result_rules():
    results, summary = to_results(PAGES, {"shot-01.png": {"name": "ui-shot-01.png"}})
    by = {r.name: r for r in results}

    home = by["Page /"]
    assert home.status == "passed" and home.screenshot == "ui-shot-01.png"  # other sites' failures don't count
    assert "Other sites (not counted): 1" in (home.error or "")
    assert (by["Page /cart"].status, by["Page /cart"].severity, by["Page /cart"].code) == ("failed", "high", "UI-HTTP")
    assert "linked from /" in by["Page /cart"].actual
    product = by["Page /product"]
    assert (product.status, product.severity, product.code) == ("failed", "medium", "UI-JS")
    assert "TypeError: x is undefined" in product.error and "404  http://localhost/api/price" in product.error
    assert (by["Page /gone"].status, by["Page /gone"].severity) == ("failed", "high")

    # Nothing untested is reported as a pass.
    assert by["Forms"].status == "skipped" and by["Links not opened"].status == "skipped" and "/logout" in by["Links not opened"].description
    assert by["Pages not visited"].status == "inconclusive"
    assert summary["pages"] == 4 and summary["brokenPages"] == 2 and summary["jsErrors"] == 1 and summary["failedRequests"] == 1
    assert summary["passed"] == 1 and summary["failed"] == 3


SITE = {
    "site/requirements.txt": "flask\n",
    "site/app.py": (
        "from flask import Flask\napp = Flask(__name__)\nhits = {'logout': 0}\n\n"
        "@app.route('/')\ndef home():\n"
        "    return ('<html><head><title>Shop</title></head><body><h1>Shop</h1>'\n"
        "            '<a href=\"/about\">About</a> <a href=\"/broken\">Broken</a> <a href=\"/js\">JS</a>'\n"
        "            '<a href=\"/logout\">Log out</a> <a href=\"https://example.com/\">Elsewhere</a>'\n"
        "            '<form method=\"post\" action=\"/order\"><input name=\"q\"><button>Buy</button></form></body></html>')\n\n"
        "@app.route('/about')\ndef about():\n    return f'<html><body>About. logout hits: {hits[\"logout\"]}</body></html>'\n\n"
        "@app.route('/broken')\ndef broken():\n    return 'boom', 500\n\n"
        "@app.route('/js')\ndef js():\n    return '<html><body>JS<script>notDefinedAnywhere()</script></body></html>'\n\n"
        "@app.route('/logout')\ndef logout():\n    hits['logout'] += 1\n    return 'bye'\n\n"
        "@app.route('/order', methods=['POST'])\ndef order():\n    raise RuntimeError('a form was submitted')\n\n"
        "if __name__ == '__main__':\n    app.run(host='0.0.0.0', port=5000)\n"
    ),
    "site/templates/index.html": "<html></html>",
}


def _shopper(system: str, prompt: str) -> str:
    """A scripted stand-in for the AI: type into the search field, then press Buy."""
    import re as _re

    field = _re.search(r'\[(\d+)\] field\[text\] "q"', prompt)
    buy = _re.search(r'\[(\d+)\] button "Buy" \(submits a form\)', prompt)
    if "with 'socks'" not in prompt and field:
        return json.dumps({"action": "fill", "id": int(field.group(1)), "text": "socks"})
    if buy:
        return json.dumps({"action": "click", "id": int(buy.group(1))})
    return json.dumps({"action": "done", "reason": "order page reached"})


@pytest.mark.docker
def test_real_browser_against_a_real_sandbox(client, monkeypatch):
    """End to end: build a real site in the sandbox, crawl it with the real browser container."""
    from app.config import settings

    from .conftest import make_zip, wait_ready, wait_run
    from .test_sandbox import _wait_sandbox

    monkeypatch.setattr(settings, "sandbox_autostart", True)
    monkeypatch.setattr(settings, "auto_run_checks", False)
    docker.reset_status_cache()
    if not docker.status()[0]:
        pytest.skip("Docker is not available")
    r = client.post(
        "/api/v1/products/zip",
        files={"file": ("site.zip", make_zip(SITE), "application/zip")},
        data={"name": "site", "checks": "ui", "ownerEmail": "owner@example.com"},
    )
    pid = r.json()["id"]
    wait_ready(client, pid)
    product = _wait_sandbox(client, pid, timeout=600)
    assert product["sandbox"]["status"] == "running", client.get(f"/api/v1/products/{pid}/sandbox/logs").text
    try:
        start = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "ui", "options": {"maxPages": 10}})
        assert start.status_code == 201, start.text
        run = wait_run(client, start.json()["id"], timeout=900)
        assert run["status"] == "completed", (run["statusDetail"], run["error"], [(x["name"], x["error"]) for x in run["results"]])
        by = {x["name"]: x for x in run["results"]}
        assert by["Page /"]["status"] == "passed" and by["Page /about"]["status"] == "passed", by
        assert (by["Page /broken"]["status"], by["Page /broken"]["severity"]) == ("failed", "high")
        assert by["Page /js"]["code"] == "UI-JS" and "notDefinedAnywhere" in by["Page /js"]["error"]
        assert "/logout" in by["Links not opened"]["description"]
        assert by["Forms"]["status"] == "skipped"
        assert "Page /logout" not in by and not any("example.com" in n for n in by)
        # Real screenshots, served as PNG; sandbox-internal addresses never shown.
        shot = by["Page /"]["screenshot"]
        img = client.get(f"/api/v1/test-runs/{run['id']}/artifacts/{shot}")
        assert img.status_code == 200 and img.content[:8] == b"\x89PNG\r\n\x1a\n"
        report = client.get(f"/api/v1/test-runs/{run['id']}/artifacts/ui-results.json").text
        assert product["sandbox"]["url"] in report
        assert run["summary"]["pages"] == 4 and run["summary"]["brokenPages"] == 1
        assert by["AI journeys"]["status"] == "skipped"  # no AI key in tests: skipped, never passed

        # AI journeys with a scripted model (tests never use the real key): real browser, real app.
        from app.testing.adapters import ui_adapter

        monkeypatch.setattr(ui_adapter, "ASK", _shopper)
        journey = lambda approved: wait_run(client, client.post(  # noqa: E731
            f"/api/v1/products/{pid}/test-runs",
            json={"capability": "ui", "options": {"maxPages": 2, "goals": ["Order socks"], "allowFormSubmit": approved}, "approved": approved},
        ).json()["id"], timeout=600)  # fmt: skip

        refused = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "ui", "options": {"allowFormSubmit": True}})
        assert refused.status_code == 422 and "Approval required to submit forms" in refused.text

        run = journey(False)
        j = next(x for x in run["results"] if x["name"] == "Journey: Order socks")
        assert run["status"] == "completed" and (j["status"], j["code"]) == ("inconclusive", "UI-APPROVAL"), j
        assert "with 'socks'" in j["reproduction"] and j["screenshot"]
        logs = client.get(f"/api/v1/products/{pid}/sandbox/logs").text
        assert "POST /order" not in logs  # the form never reached the app

        run = journey(True)
        j = next(x for x in run["results"] if x["name"] == "Journey: Order socks")
        assert (j["status"], j["severity"], j["code"]) == ("failed", "high", "UI-HTTP"), j  # the app's 500, a browser fact
        assert run["approvedBy"] and run["summary"]["formSubmitsAllowed"] is True
        assert "POST /order" in client.get(f"/api/v1/products/{pid}/sandbox/logs").text  # so the check above means something
    finally:
        client.delete(f"/api/v1/products/{pid}/sandbox")
        client.delete(f"/api/v1/products/{pid}")


# ── AI journeys: every step is checked; failures come from browser facts only ─────
HOME = {
    "type": "state", "path": "/", "title": "Shop", "text": "Welcome",
    "elements": [
        {"id": 1, "tag": "a", "text": "About", "href": "http://localhost:5000/about"},
        {"id": 2, "tag": "input", "type": "text", "name": "q", "text": "q", "inForm": True},
        {"id": 3, "tag": "button", "type": "", "text": "Buy", "inForm": True, "submits": True},
    ],
}  # fmt: skip


class FakeBrowser:
    def __init__(self, replies=None):
        self.sent, self.replies = [], list(replies or [])

    def send(self, cmd, timeout_s, should_cancel):
        self.sent.append(cmd)
        return self.replies.pop(0) if self.replies else {**HOME, "screenshot": cmd.get("shot")}


def _script(*steps):
    replies = iter(steps)
    return lambda system, prompt: json.dumps(next(replies))


def _journey(ask, browser, allow=False, steps=6):
    from app.testing.adapters.ui_journeys import Journey, run_journey

    return run_journey(ask, browser, 1, Journey(name="Buy", goal="Buy socks"), steps, time.monotonic() + 60, allow, lambda t: t, lambda: False)


def test_journey_never_submits_a_form_without_approval():
    browser = FakeBrowser()
    rec = _journey(_script({"action": "fill", "id": 2, "text": "socks"}, {"action": "click", "id": 3}), browser)
    assert rec["end"] == "needs-approval"
    assert [c["cmd"] for c in browser.sent] == ["open", "fill"]  # the submit click never reached the browser
    from app.testing.adapters.ui_journeys import journey_results

    (r,) = journey_results([rec], {})
    assert r.status == "inconclusive" and r.code == "UI-APPROVAL"  # not a pass


def test_journey_with_approval_sends_the_click_and_fails_on_browser_facts():
    after = {**HOME, "path": "/order", "responses": [{"url": "http://localhost:5000/order", "status": 500}], "pageErrors": ["TypeError: x"]}
    browser = FakeBrowser([HOME, after])
    rec = _journey(_script({"action": "click", "id": 3}, {"action": "done", "reason": "ordered"}), browser, allow=True)
    assert [c["cmd"] for c in browser.sent] == ["open", "click"]
    from app.testing.adapters.ui_journeys import journey_results

    (r,) = journey_results([rec], {})
    assert (r.status, r.severity, r.code) == ("failed", "high", "UI-HTTP")  # the AI said done; the 500 decides
    assert "TypeError: x" in r.error and '1. click button "Buy" (submits a form) -> /order' in r.reproduction


def test_journey_handles_bad_ai_replies_and_unknown_elements():
    browser = FakeBrowser()
    ask = _script({"action": "click", "id": 99}, {"action": "rm -rf /"}, {"action": "click", "id": 1}, {"action": "done"})
    rec = _journey(ask, browser)
    assert [c["cmd"] for c in browser.sent] == ["open", "click"] and browser.sent[1]["id"] == 1
    from app.testing.adapters.ui_journeys import journey_results

    (r,) = journey_results([rec], {})
    assert r.status == "passed" and "No element 99" in r.reproduction


def test_ai_errors_and_limits_are_never_a_pass():
    from app.testing.adapters.ui_journeys import journey_results

    def broken(system, prompt):
        raise RuntimeError("No credit left on the AI account")

    rec = _journey(broken, FakeBrowser())
    assert rec["end"] == "ai" and journey_results([rec], {})[0].status == "inconclusive"
    rec = _journey(_script(*[{"action": "click", "id": 1}] * 3), FakeBrowser(), steps=3)
    assert rec["end"] == "limit" and journey_results([rec], {})[0].status == "inconclusive"


def test_plan_is_validated():
    from app.testing.adapters.ui_journeys import plan

    reply = {"journeys": [
        {"name": "Search", "goal": "Search for socks", "startPath": "http://evil.example/"},
        {"name": "Search again", "goal": "search for socks", "startPath": "/"},
        {"name": "About", "goal": "Read the about page", "startPath": "/about"},
    ]}  # fmt: skip
    seen = {}

    def ask(system, prompt):
        seen["prompt"] = prompt
        return "Sure! " + json.dumps(reply)

    journeys = plan(ask, {"applicationType": "fullstack"}, [{"path": "/", "title": "Shop", "status": 200}], HOME, 3, lambda t: t.replace("secret-token", "[REDACTED]"))
    assert [(j.name, j.start_path) for j in journeys] == [("Search", "/"), ("About", "/about")]  # off-site path reset, duplicate dropped
    assert '[3] button "Buy" (submits a form)' in seen["prompt"]


def test_form_submits_need_approval():
    o = UiTestOptions.model_validate({"allowFormSubmit": True})
    assert o.needs_approval() is True
    assert UiTestOptions.model_validate({}).needs_approval() is False
    with pytest.raises(ValidationError):
        UiTestOptions.model_validate({"goals": ["x" * 201]})
    from app.testing.service import APPROVAL_MESSAGE

    assert APPROVAL_MESSAGE["ui"] == "Approval required to submit forms."


@pytest.mark.docker
@pytest.mark.skipif(os.environ.get("AGNOGUARD_TEST_LIVE_AI") != "1", reason="uses the real AI key and credit; set AGNOGUARD_TEST_LIVE_AI=1")
def test_live_ai_journeys(client, monkeypatch):
    """By hand only: the real model from backend/.env plans and walks journeys on the test shop."""
    from dotenv import dotenv_values
    from pydantic import SecretStr

    from app.config import BACKEND_DIR, settings

    from .conftest import make_zip, wait_ready, wait_run
    from .test_sandbox import _wait_sandbox

    env = dotenv_values(BACKEND_DIR / ".env")
    if not env.get("AGNOGUARD_AI_API_KEY"):
        pytest.skip("No AI key in backend/.env")
    monkeypatch.setattr(settings, "ai_api_key", SecretStr(env["AGNOGUARD_AI_API_KEY"]))
    monkeypatch.setattr(settings, "ai_provider", env.get("AGNOGUARD_AI_PROVIDER") or "openrouter")
    monkeypatch.setattr(settings, "ai_model", env.get("AGNOGUARD_AI_MODEL") or "")
    monkeypatch.setattr(settings, "sandbox_autostart", True)
    docker.reset_status_cache()
    pid = client.post(
        "/api/v1/products/zip",
        files={"file": ("site.zip", make_zip(SITE), "application/zip")},
        data={"name": "site", "checks": "ui", "ownerEmail": "owner@example.com"},
    ).json()["id"]
    wait_ready(client, pid)
    assert _wait_sandbox(client, pid, timeout=600)["sandbox"]["status"] == "running"
    try:
        r = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "ui", "options": {"maxPages": 5, "maxJourneys": 2, "maxSteps": 6}})
        run = wait_run(client, r.json()["id"], timeout=900)
        journeys = [x for x in run["results"] if x["name"].startswith("Journey: ") or x["name"] == "AI journeys"]
        print(json.dumps([{k: j[k] for k in ("name", "status", "code", "description", "reproduction")} for j in journeys], indent=2))
        assert run["status"] == "completed" and journeys and all(j["name"] != "AI journeys" for j in journeys), journeys
        assert run["summary"]["aiModel"] and run["summary"]["formSubmitsAllowed"] is False
        assert "POST /order" not in client.get(f"/api/v1/products/{pid}/sandbox/logs").text
    finally:
        client.delete(f"/api/v1/products/{pid}/sandbox")
        client.delete(f"/api/v1/products/{pid}")


def test_only_real_pngs_become_evidence(tmp: Path, monkeypatch):
    from app.testing import evidence

    monkeypatch.setattr(evidence, "evidence_root", lambda: tmp / "evidence")
    out = tmp / "out"
    out.mkdir()
    (out / "shot-01.png").write_bytes(_png())
    (out / "shot-02.png").write_bytes(b"<script>alert(1)</script>")  # not a PNG
    pages = [{"path": "/", "screenshot": "shot-01.png"}, {"path": "/x", "screenshot": "shot-02.png"}, {"path": "/y", "screenshot": "../../secret.png"}]
    stored = _store_screenshots("run_0123456789ab", out, pages)
    assert list(stored) == ["shot-01.png"] and stored["shot-01.png"]["kind"] == "screenshot"
