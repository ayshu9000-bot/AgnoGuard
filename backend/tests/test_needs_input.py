"""A check that meets a sign-in, a code or a CAPTCHA it cannot pass stops, saves where it was, and
continues from there when the owner answers. Values typed by the owner are never stored in the clear."""

import importlib
import json
import sys
import time
import types
from pathlib import Path

import pytest
from sqlalchemy import select

from app import assessments, product_settings
from app.config import settings
from app.db import SessionLocal
from app.jobs import enqueue
from app.models import AuditLog, Product, TestRun
from app.testing import needs_input
from app.testing import service as testing
from app.testing.adapters.base import AdapterOutcome, ResultData

from .conftest import make_zip, mark_built, wait_ready

APP = {"svc/requirements.txt": "fastapi\n", "svc/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"}


# ── The rules that decide "this is a wall" ────────────────────────────────────
@pytest.fixture(scope="module")
def crawler():
    """ui_crawler.py runs inside Docker with Playwright; here only its plain-Python rules are used."""
    stub = types.ModuleType("playwright.sync_api")
    stub.Error = Exception  # type: ignore[attr-defined]
    stub.sync_playwright = lambda: None  # type: ignore[attr-defined]
    saved = {k: sys.modules.get(k) for k in ("playwright", "playwright.sync_api")}
    sys.modules["playwright"] = types.ModuleType("playwright")
    sys.modules["playwright.sync_api"] = stub
    try:
        yield importlib.import_module("app.testing.adapters.ui_crawler")
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


RULES = needs_input.crawler_rules()


def test_a_redirect_to_the_login_page_is_a_wall(crawler):
    found = {"login": True}
    wall = crawler.classify_wall(found, 200, "/dashboard", "/login", "Sign in", RULES)
    assert wall and wall["kind"] == "login" and "/dashboard" in wall["reason"]


def test_the_login_page_opened_on_purpose_is_not_a_wall(crawler):
    assert crawler.classify_wall({"login": True}, 200, "/login", "/login", "Sign in", RULES) is None
    assert crawler.classify_wall({"login": True}, 200, "/signup", "/signup", "Create account", RULES) is None


def test_a_password_field_on_an_ordinary_page_is_a_wall(crawler):
    assert crawler.classify_wall({"login": True}, 200, "/", "/", "Welcome back", RULES)["kind"] == "login"


def test_401_and_403_are_walls(crawler):
    for status in (401, 403):
        assert crawler.classify_wall({}, status, "/admin", "/admin", "", RULES)["kind"] == "login"
    assert crawler.classify_wall({}, 200, "/admin", "/admin", "", RULES) is None
    assert crawler.classify_wall({}, 404, "/nope", "/nope", "", RULES) is None


def test_a_code_field_and_a_captcha_are_walls(crawler):
    assert crawler.classify_wall({"otp": True}, 200, "/verify", "/verify", "", RULES)["kind"] == "otp"
    assert crawler.classify_wall({"captcha": True, "login": True}, 200, "/login", "/login", "", RULES)["kind"] == "captcha"
    # The words alone count only next to a text field.
    text = "Enter the verification code we sent you"
    assert crawler.classify_wall({"_textInput": True}, 200, "/v", "/v", text, RULES)["kind"] == "otp"
    assert crawler.classify_wall({"_textInput": False}, 200, "/v", "/v", text, RULES) is None


def test_only_the_asked_kinds_are_looked_for_after_signing_in(crawler):
    found = {"login": True, "otp": True}
    assert crawler.classify_wall(found, 200, "/a", "/a", "", RULES, kinds=("captcha",)) is None
    assert crawler.classify_wall(found, 200, "/a", "/a", "", RULES, kinds=("captcha", "otp"))["kind"] == "otp"


# ── Saved state and what the owner types ──────────────────────────────────────
def test_the_crawlers_report_is_cleaned():
    assert needs_input.need_from_crawler({"kind": "nope"}) is None
    assert needs_input.need_from_crawler("x") is None
    need = needs_input.need_from_crawler({"kind": "login", "reason": "  too\n many   spaces ", "path": "//evil.com", "screenshot": "../../x.png"})
    assert need["path"] == "/" and need["screenshot"] is None and need["reason"] == "too many spaces"
    assert [f["name"] for f in need["fields"]] == ["username", "password"]
    assert needs_input.need_from_crawler({"kind": "captcha"})["fields"] == []


def test_only_the_asked_fields_are_accepted():
    assert needs_input.check_values("login", {"username": " a ", "password": "b"}) == {"username": "a", "password": "b"}
    with pytest.raises(needs_input.InputError, match="Missing"):
        needs_input.check_values("login", {"username": "a"})
    with pytest.raises(needs_input.InputError, match="Unexpected"):
        needs_input.check_values("login", {"username": "a", "password": "b", "role": "admin"})
    with pytest.raises(needs_input.InputError, match="single line"):
        needs_input.check_values("otp", {"code": "12\n34"})
    assert needs_input.check_values("captcha", {}) == {}


def test_saved_state_keeps_the_cookies_encrypted(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "pause.json").write_text("{}", encoding="utf-8")
    (out / "storage.json").write_text('{"cookies": [{"name": "sid", "value": "LIVE-SESSION-VALUE"}]}', encoding="utf-8")
    needs_input.save_pause("run_state1", out)
    stored = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in (settings.pauses_dir / "run_state1").rglob("*") if p.is_file())
    assert "LIVE-SESSION-VALUE" not in stored
    back = tmp_path / "back"
    assert needs_input.restore("run_state1", back)
    assert "LIVE-SESSION-VALUE" in (back / "storage.json").read_text(encoding="utf-8")
    needs_input.clear("run_state1")
    assert not needs_input.has_saved_state("run_state1")


def test_typed_values_are_encrypted_and_read_once():
    needs_input.store_input("run_once1", {"code": "493827"})
    assert "493827" not in (settings.pauses_dir / "run_once1" / "input.enc").read_text(encoding="utf-8")
    assert needs_input.take_input("run_once1") == {"code": "493827"}
    assert needs_input.take_input("run_once1") == {}
    needs_input.clear("run_once1")


def test_a_bad_run_id_cannot_leave_the_folder():
    with pytest.raises(needs_input.InputError):
        needs_input.pause_dir("../../etc")


# ── The whole flow: stop, wait, answer, continue ──────────────────────────────
class _Site:
    """Stands in for the browser step: asks for a sign-in, then (when continued) finishes."""

    capability = "ui"
    tool = "fake-ui"

    def __init__(self):
        self.calls: list[dict] = []

    def version(self) -> str:
        return "0"

    def run(self, ctx):
        self.calls.append({"resuming": ctx.resuming, "login": dict(ctx.login or {}), "input": dict(ctx.input_values), "skip": ctx.skip_walls, "secrets": list(ctx.secrets)})
        if not ctx.resuming and not ctx.skip_walls:
            out = ctx.work_dir / "out"
            out.mkdir()
            (out / "pause.json").write_text(json.dumps({"pages": [{"path": "/"}]}), encoding="utf-8")
            (out / "storage.json").write_text("{}", encoding="utf-8")
            needs_input.save_pause(ctx.run_id, out)
            need = needs_input.need_from_crawler({"kind": "login", "reason": "/dashboard sends you to a sign-in page (/login).", "path": "/dashboard", "pagesDone": 1, "pagesWaiting": 4})
            return AdapterOutcome("needs-input", self.tool, "0", detail=need["reason"], pause=need)
        return AdapterOutcome("completed", self.tool, "0", results=[ResultData("Crawl", "passed", description="5 pages")], summary={"pages": 5})


@pytest.fixture
def waiting_run(client, monkeypatch):
    site = _Site()
    monkeypatch.setitem(testing.ADAPTERS, "ui", site)
    r = client.post("/api/v1/products/zip", files={"file": ("svc.zip", make_zip(APP), "application/zip")}, data={"name": "gated", "checks": "ui", "ownerEmail": "o@example.com"})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    wait_ready(client, pid)
    mark_built(pid)
    with SessionLocal() as db:
        product = db.get(Product, pid)
        product.discovery = {**(product.discovery or {}), "applicationType": "web-app"}  # a site with a UI, so the UI check applies
        db.commit()
        current = assessments.latest(db, pid)
        run = TestRun(product_id=pid, assessment_id=current.id, capability="ui", target_url="http://127.0.0.1:9", options={}, owner_id="usr_test", status="queued")
        db.add(run)
        db.commit()
        enqueue(db, "testing.run", "usr_test", pid, {"runId": run.id})
        run_id = run.id
    yield client, pid, run_id, site
    client.delete(f"/api/v1/products/{pid}")
    needs_input.clear(run_id)


def _wait(client, run_id, wanted, timeout=30):
    deadline = time.time() + timeout
    body = {}
    while time.time() < deadline:
        body = client.get(f"/api/v1/test-runs/{run_id}").json()
        if body["status"] in wanted:
            return body
        time.sleep(0.3)
    raise AssertionError(f"run stayed {body.get('status')}, wanted {wanted}")


def test_a_check_that_needs_a_login_waits_instead_of_failing(waiting_run):
    client, pid, run_id, _ = waiting_run
    body = _wait(client, run_id, {"needs-input", "completed", "error"})
    assert body["status"] == "needs-input"
    assert body["results"] == []  # nothing is reported as passed or failed yet
    need = body["pause"]["need"]
    assert need["kind"] == "login" and need["path"] == "/dashboard" and need["pagesDone"] == 1
    assert [f["name"] for f in need["fields"]] == ["username", "password"]
    check = next(c for c in client.get(f"/api/v1/products/{pid}").json()["assessment"]["checks"] if c["key"] == "ui")
    assert check["status"] == "needs-input" and check["runId"] == run_id
    # A second run of the same check is refused while this one waits.
    again = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "ui"})
    assert again.status_code == 409 and "waiting for your input" in again.json()["detail"]


def test_the_owner_answers_and_the_run_continues(waiting_run):
    client, pid, run_id, site = waiting_run
    _wait(client, run_id, {"needs-input"})
    secret = "S3cret-Pass-9!"
    r = client.post(f"/api/v1/test-runs/{run_id}/input", json={"action": "provide", "values": {"username": "tester@example.com", "password": secret}, "save": True})
    assert r.status_code == 200, r.text
    body = _wait(client, run_id, {"completed", "error", "blocked"})
    assert body["status"] == "completed" and body["pause"] is None
    assert body["summary"]["continuedAfterInput"] == 1
    resumed = site.calls[-1]
    assert resumed["resuming"] is True and resumed["login"] == {"username": "tester@example.com", "password": secret}
    assert secret in resumed["secrets"]  # so it is removed from any evidence
    assert not needs_input.has_saved_state(run_id)  # nothing is kept once it has finished
    # "Save" made it the product's test login; the typed password is nowhere readable.
    with SessionLocal() as db:
        assert product_settings.login_config(db, pid)["username"] == "tester@example.com"
        entries = db.scalars(select(AuditLog).where(AuditLog.target_id == run_id)).all()
    actions = {e.action for e in entries}
    assert {"testing.run.paused", "testing.run.input"} <= actions
    assert secret not in json.dumps([e.detail for e in entries]) and secret not in json.dumps(body)
    assert next(e for e in entries if e.action == "testing.run.input").detail["fields"] == ["password", "username"]


def test_wrong_fields_are_refused_and_the_run_keeps_waiting(waiting_run):
    client, _, run_id, _ = waiting_run
    _wait(client, run_id, {"needs-input"})
    bad = client.post(f"/api/v1/test-runs/{run_id}/input", json={"action": "provide", "values": {"username": "a"}})
    assert bad.status_code == 422 and "Missing" in bad.json()["detail"]
    nosaved = client.post(f"/api/v1/test-runs/{run_id}/input", json={"action": "use-saved"})
    assert nosaved.status_code == 422
    assert client.get(f"/api/v1/test-runs/{run_id}").json()["status"] == "needs-input"


def test_skipping_continues_without_asking_again(waiting_run):
    client, _, run_id, site = waiting_run
    _wait(client, run_id, {"needs-input"})
    assert client.post(f"/api/v1/test-runs/{run_id}/input", json={"action": "skip"}).status_code == 200
    assert _wait(client, run_id, {"completed", "error"})["status"] == "completed"
    assert site.calls[-1]["skip"] is True and site.calls[-1]["input"] == {}


def test_cancelling_a_waiting_run_deletes_its_saved_state(waiting_run):
    client, _, run_id, _ = waiting_run
    _wait(client, run_id, {"needs-input"})
    assert needs_input.has_saved_state(run_id)
    assert client.post(f"/api/v1/test-runs/{run_id}/cancel").json()["status"] == "cancelled"
    assert not needs_input.has_saved_state(run_id)
    assert client.post(f"/api/v1/test-runs/{run_id}/input", json={"action": "skip"}).status_code == 409


def test_a_run_that_waits_too_long_ends_as_blocked_never_passed(waiting_run, monkeypatch):
    client, _, run_id, _ = waiting_run
    _wait(client, run_id, {"needs-input"})
    monkeypatch.setattr(settings, "pause_keep_hours", 0)
    assert testing.expire_waiting_runs() >= 1
    body = client.get(f"/api/v1/test-runs/{run_id}").json()
    assert body["status"] == "blocked" and "too long" in body["statusDetail"]
    assert not needs_input.has_saved_state(run_id)


def test_after_too_many_answers_it_stops_asking(waiting_run, monkeypatch):
    client, _, run_id, site = waiting_run
    monkeypatch.setattr(settings, "max_input_attempts", 1)
    _wait(client, run_id, {"needs-input"})
    client.post(f"/api/v1/test-runs/{run_id}/input", json={"action": "provide", "values": {"username": "a", "password": "wrongpass"}})
    _wait(client, run_id, {"completed", "error", "needs-input"})
    assert site.calls[-1]["skip"] is True  # the cap was reached: the wall is recorded instead of asked about again


# ── Checks started by the agent workflow ──────────────────────────────────────
def test_a_dev_server_refusing_the_host_name_is_not_a_login_wall(crawler):
    # What a Vite dev server answers when the browser reaches it as host.docker.internal.
    blocked = 'Blocked request. This host ("host.docker.internal") is not allowed. To allow this host, add it to `server.allowedHosts`.'
    assert crawler.classify_wall({}, 403, "/", "/", blocked, RULES) is None
    assert crawler.classify_wall({}, 403, "/", "/", "Forbidden", RULES)["kind"] == "login"


def test_a_check_waiting_for_input_is_never_a_pass_in_the_agent_workflow(monkeypatch):
    from unittest.mock import patch

    from app.orchestration.schemas.state_schemas import CheckStateRecord, SandboxStateRecord
    from app.orchestration.state import create_initial_engineering_state
    from app.orchestration.subgraphs.qa_subgraph import qa_execute_node

    state = create_initial_engineering_state(workflow_run_id="wf_wait_01", assessment_id="asmt_wait_01", product_id="prd_0123456789ab", owner_id="user_wait_01")
    state["sandbox"] = SandboxStateRecord(status="ready", target_url="http://127.0.0.1:8000")
    state["metadata"] = {"application_profile": {"sourceType": "zip", "applicationType": "web-app"}}
    state["check_states"] = {"c1": CheckStateRecord(check_execution_id="c1", capability="ui", subgraph="qa", status="planned")}
    need = needs_input.need_from_crawler({"kind": "login", "reason": "/ sends you to a sign-in page (/login).", "path": "/"})
    waiting = AdapterOutcome("needs-input", "playwright", "1.49.1", detail=need["reason"], pause=need)
    module = "app.orchestration.subgraphs.qa_subgraph"
    with patch(f"{module}.UiAdapter.run", return_value=waiting), patch(f"{module}.testing_service.park_for_input", return_value=True) as park:
        check = qa_execute_node(state)["check_states"]["c1"]
    assert (check.status, check.outcome) == ("waiting", "not-run")
    assert "Waiting for your input" in check.detail
    assert park.call_args.args[1] == "prd_0123456789ab" and park.call_args.args[3] == "ui"


def test_the_agent_workflow_runs_the_browser_like_a_run_started_by_hand(client, monkeypatch):
    r = client.post("/api/v1/products/zip", files={"file": ("svc.zip", make_zip(APP), "application/zip")}, data={"name": "agentctx", "checks": "ui", "ownerEmail": "o@example.com"})
    pid = r.json()["id"]
    wait_ready(client, pid)
    mark_built(pid)
    monkeypatch.setattr(testing, "_sandbox_network", lambda product, url: ("agnoguard-sandbox-net", "http://localhost:3000"))
    with SessionLocal() as db:
        product = db.get(Product, pid)
        product_settings.put(db, product, "login", "username", "tester@example.com", False)
        product_settings.put(db, product, "login", "password", "Right-Pass-1", True)
    ctx = testing.agent_run_context(pid, "ui", "http://127.0.0.1:9")
    assert ctx["sandbox_network"] == "agnoguard-sandbox-net" and ctx["sandbox_inner_url"] == "http://localhost:3000"
    assert ctx["login"]["username"] == "tester@example.com" and "Right-Pass-1" in ctx["secrets"]
    assert testing.agent_run_context(pid, "api", "http://127.0.0.1:9")["sandbox_network"] is None
    client.delete(f"/api/v1/products/{pid}")


def test_a_parked_check_becomes_a_run_the_owner_can_answer(waiting_run):
    client, pid, _, _ = waiting_run
    need = needs_input.need_from_crawler({"kind": "otp", "reason": "/verify shows a one-time code step.", "path": "/verify"})
    outcome = AdapterOutcome("needs-input", "playwright", "1.49.1", detail=need["reason"], pause=need)
    assert testing.park_for_input("", pid, "run_pa12345678ab", "ui", "http://127.0.0.1:9", {}, outcome)
    body = client.get("/api/v1/test-runs/run_pa12345678ab").json()
    assert body["status"] == "needs-input" and body["pause"]["need"]["kind"] == "otp"
    assert client.post("/api/v1/test-runs/run_pa12345678ab/cancel").json()["status"] == "cancelled"


# ── Sign-in screens without a password field (email or phone code, Google, Apple) ──
EMAIL_SCREEN = "Welcome back Sign in Enter your email to get a code Continue with Google"


def test_an_email_code_sign_in_screen_is_a_wall(crawler):
    found = {"signin": True, "_links": 0, "_textInput": True}
    wall = crawler.classify_wall(found, 200, "/", "/", EMAIL_SCREEN, RULES)
    assert wall and wall["kind"] == "login" and "sign-in screen" in wall["reason"]


def test_a_busy_home_page_with_a_newsletter_box_is_not_a_sign_in_wall(crawler):
    found = {"signin": True, "_links": 14, "_textInput": True}
    assert crawler.classify_wall(found, 200, "/", "/", "Shop now Sign in Subscribe: enter your email", RULES) is None
    assert crawler.classify_wall({"signin": True, "_links": 1}, 200, "/", "/", "Subscribe to our newsletter", RULES) is None  # an email box without a sign-in prompt


def test_the_login_page_opened_on_purpose_is_still_not_a_wall_without_a_password_field(crawler):
    found = {"signin": True, "_links": 0}
    assert crawler.classify_wall(found, 200, "/login", "/login", EMAIL_SCREEN, RULES) is None
    assert crawler.classify_wall(found, 200, "/signup", "/signup", EMAIL_SCREEN, RULES) is None


def test_being_sent_to_an_email_sign_in_page_is_a_wall_and_remembers_where(crawler):
    wall = crawler.classify_wall({"signin": True, "_links": 0}, 200, "/dashboard", "/auth", EMAIL_SCREEN, RULES)
    assert wall["kind"] == "login" and wall["loginPath"] == "/auth"


def test_a_screen_that_only_signs_in_through_another_company_is_its_own_kind(crawler):
    wall = crawler.classify_wall({"_links": 0}, 200, "/", "/", "Sign in Continue with Google Continue with Apple", RULES)
    assert wall["kind"] == "social-login" and "another company" in wall["reason"]
    assert crawler.classify_wall({"_links": 9}, 200, "/", "/", "Follow us. Sign in with Google", RULES) is None
    need = needs_input.need_from_crawler(wall)
    assert need["fields"] == [] and "can't be tested from here" in need["help"]
    assert needs_input.check_values("social-login", {}) == {}


def test_the_password_rules_still_work(crawler):
    assert crawler.classify_wall({"login": True}, 200, "/dashboard", "/login", "Sign in", RULES)["kind"] == "login"
    assert crawler.classify_wall({}, 403, "/admin", "/admin", "Forbidden", RULES)["kind"] == "login"
    assert crawler.classify_wall({"otp": True}, 200, "/v", "/v", "", RULES)["kind"] == "otp"  # a code screen is still a code screen


def test_a_waiting_social_sign_in_is_explained_and_can_only_be_skipped_or_stopped():
    from app import guidance
    from app.models import TestRun

    run = TestRun(product_id="p", capability="ui", status="needs-input", target_url="x", options={}, owner_id="u", pause={"need": {"kind": "social-login", "path": "/", "reason": "r"}})
    g = guidance.explain("ui", "needs-input", None, run)
    assert g["code"] == "needs-social-login" and g["result"] == "waiting"
    assert "normal sign-in" in g["fix"]


# ── Exploring a single-page app: only safe clicks ─────────────────────────────
EXPLORE_RULES = json.loads((Path(__file__).resolve().parent.parent / "app" / "testing" / "explore_rules.json").read_text(encoding="utf-8"))
HERE = "http://app.test/"


def _el(text, tag="button", **kw):
    return {"tag": tag, "text": text, "href": kw.pop("href", None), "name": kw.pop("name", None), "submits": kw.pop("submits", False), "disabled": kw.pop("disabled", False), **kw}


def _same(url):
    return url.startswith("http://app.test")


def test_the_explorer_clicks_navigation_but_never_anything_that_could_change_data(crawler):
    elements = [_el("Orders"), _el("Reports"), _el("Settings", tag="div"), _el("Log out"), _el("Sign out"), _el("Delete account"), _el("Pay now"), _el("Place order"),
                _el("Send code"), _el("Save note", submits=True), _el("Unsubscribe"), _el("Reset password"), _el("Cancel subscription"), _el("Download report"), _el("Post comment")]
    keep, left_alone = crawler.pick_candidates(elements, EXPLORE_RULES, HERE, _same)
    assert [e["text"] for e in keep] == ["Orders", "Reports", "Settings"]
    assert {x["text"] for x in left_alone} == {"Log out", "Sign out", "Delete account", "Pay now", "Place order", "Send code", "Save note", "Unsubscribe", "Reset password", "Cancel subscription", "Download report", "Post comment"}
    assert all(x["why"] for x in left_alone)


def test_the_explorer_stays_on_the_site_and_leaves_ordinary_links_to_the_page_crawl(crawler):
    elements = [_el("Partner site", tag="a", href="https://example.org/"), _el("About", tag="a", href="http://app.test/about"), _el("Top", tag="a", href="http://app.test/#top"), _el("Disabled", disabled=True), _el("")]
    keep, left_alone = crawler.pick_candidates(elements, EXPLORE_RULES, HERE, _same)
    assert [e["text"] for e in keep] == ["Top"]  # same page, a button-like link; /about is crawled as a page
    assert left_alone == [{"text": "Partner site", "why": "goes to another site"}]


def test_harmless_words_that_only_look_like_dangerous_ones_are_still_clicked(crawler):
    elements = [_el("Posts"), _el("Payments overview"), _el("Saved items"), _el("Reports"), _el("Sending options guide")]
    keep, left_alone = crawler.pick_candidates(elements, EXPLORE_RULES, HERE, _same)
    names = {e["text"] for e in keep}
    assert {"Posts", "Saved items", "Reports"} <= names  # a word boundary decides, not a loose substring
    assert {x["text"] for x in left_alone} >= {"Payments overview"} or "Payments overview" in names  # either is safe; never silently dropped


def test_a_screen_is_new_only_when_its_address_words_or_controls_change(crawler):
    a = crawler.screen_signature("/", "Dashboard  Orders   Reports", 4)
    assert a == crawler.screen_signature("/", "Dashboard Orders Reports", 4)  # spacing does not matter
    assert a != crawler.screen_signature("/#/orders", "Dashboard Orders Reports", 4)
    assert a != crawler.screen_signature("/", "Dashboard Orders Reports Order 1", 5)


def test_the_safety_words_live_in_a_data_file_and_cover_the_dangerous_verbs():
    words = " ".join(EXPLORE_RULES["avoid"])
    for needle in ("log", "delet", "pay", "send", "submit", "reset", "cancel", "unsubscribe"):
        assert needle in words
    assert EXPLORE_RULES["maxPerScreen"] <= 20 and EXPLORE_RULES["maxDepth"] <= 3  # bounded
