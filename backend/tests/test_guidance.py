"""Plain-language answers: every non-pass says what happened, why and what to do; one verdict; no jargon."""

import re

import pytest

from app import guidance
from app.config import settings
from app.models import TestRun

from .conftest import make_zip, wait_ready

APP = {"svc/requirements.txt": "fastapi\n", "svc/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"}
JARGON = re.compile(r"sandbox|maestro|playwright|inconclusive|orchestrat|payload|stack trace|tool error|exception|\bnull\b", re.I)


def _run(status: str, detail: str | None = None, error: str | None = None, pause: dict | None = None) -> TestRun:
    return TestRun(product_id="prd_x", capability="ui", status=status, status_detail=detail, error=error, target_url="http://x", options={}, owner_id="u", pause=pause)


# ── The message file itself ───────────────────────────────────────────────────
def test_every_rule_points_to_a_message_and_every_message_to_a_real_action():
    for lang, cat in guidance._ALL.items():
        for rule in cat["rules"]:
            assert rule["code"] in cat["codes"], (lang, rule)
        for code, entry in cat["codes"].items():
            assert entry["action"] in cat["actions"], (lang, code)
            assert {"tone", "what", "why", "fix", "action", "result"} <= set(entry), (lang, code)
            assert entry["result"] in ("waiting", "problem", "blocked", "na", "partial"), (lang, code)


def test_other_languages_have_every_message_english_has():
    en = guidance._ALL["en"]
    for lang, cat in guidance._ALL.items():
        assert set(cat["codes"]) == set(en["codes"]), lang
        assert [r["code"] for r in cat["rules"]] == [r["code"] for r in en["rules"]], lang


def test_the_words_a_new_user_sees_have_no_internal_jargon():
    cat = guidance._ALL["en"]
    texts = [t for e in cat["codes"].values() for t in (e["what"], e["why"], e["fix"])] + list(cat["answer"].values()) + list(cat["actions"].values())
    for row in cat["readiness"]["rows"].values():
        texts += [v for k, v in row.items() if k != "label"]
    for t in texts:
        assert not JARGON.search(t), t
        assert len(t) < 230, t  # short enough to read at a glance


def test_an_unknown_language_falls_back_to_english(monkeypatch):
    monkeypatch.setattr(settings, "language", "xx")
    assert guidance.catalog() is guidance._ALL["en"]
    assert guidance.explain("api", "blocked", "No API spec found")["code"] == "no-api-spec"


# ── The real texts our tools produce map to the right sentence ────────────────
@pytest.mark.parametrize(
    ("key", "status", "reason", "code"),
    [
        ("api", "blocked", "No API spec found", "no-api-spec"),
        ("api", "blocked", "Needs the backend's live URL", "mobile-needs-backend"),
        ("performance", "blocked", "Needs the backend's live URL", "mobile-needs-backend"),
        ("ui", "blocked", "Needs sandbox or live URL", "needs-app"),
        ("ui", "skipped", "No web UI", "no-web-ui"),
        ("ui", "skipped", "iOS app · UI tests need a Mac with a simulator", "mobile-ios"),
        ("ui", "skipped", "App bundle (.aab) · upload the .apk to run UI tests", "mobile-aab"),
        ("ui", "skipped", "No Android app found", "mobile-no-android"),
        ("performance", "blocked", "Production: load tests are not allowed", "production-load"),
        ("api", "ready", "Production: read-only. Start it by hand.", "production-manual"),
        ("ui", "blocked", "Source failed", "source-failed"),
        ("ui", "waiting", "Waiting for sandbox", "please-wait"),
        ("deployment", "skipped", "Not available yet", "not-built-yet"),
        ("ui", "ready", None, "not-started"),
        ("ui", "cancelled", None, "cancelled"),
    ],
)
def test_check_reasons_become_plain_sentences(key, status, reason, code):
    g = guidance.explain(key, status, reason)
    assert g["code"] == code
    assert g["what"] and g["tone"] in ("info", "warning", "danger", "success")


@pytest.mark.parametrize(
    ("detail", "code"),
    [
        ("Target unreachable", "app-unreachable"),
        ("No API spec found", "no-api-spec"),
        ("Browser couldn't start", "browser-failed"),
        ("No pages opened", "browser-failed"),
        ("Downloading the browser took too long", "browser-download"),
        ("Tool timed out", "too-slow"),
        ("Over the time limit · stopping", "too-slow"),
        ("No requests completed", "tool-failed"),
        ("Docker Desktop is not running", "docker-off"),
        ("The app answered 403: Blocked request. This host (\"host.docker.internal\") is not allowed.", "app-refused-host"),
    ],
)
def test_run_details_become_plain_sentences(detail, code):
    status = "blocked" if detail in ("Target unreachable", "No API spec found") else "failed"
    assert guidance.explain("ui", status, None, _run("blocked" if status == "blocked" else "error", detail))["code"] == code


def test_a_failure_nobody_wrote_a_sentence_for_still_says_it_is_not_a_pass():
    g = guidance.explain("ui", "failed", None, _run("error", "Something new"))
    assert g["code"] == "tool-error" and "nothing is marked as passed" in g["why"].lower()


def test_done_and_running_checks_need_no_explanation():
    assert guidance.explain("ui", "done", None) is None
    assert guidance.explain("ui", "running", None) is None


@pytest.mark.parametrize(("kind", "code"), [("login", "needs-login"), ("otp", "needs-code"), ("captcha", "needs-captcha")])
def test_a_waiting_check_says_what_it_needs_and_where(kind, code):
    run = _run("needs-input", "x", pause={"need": {"kind": kind, "path": "/dashboard", "reason": "r"}})
    g = guidance.explain("ui", "needs-input", None, run)
    assert g["code"] == code and g["action"]["kind"] == "answer" and g["result"] == "waiting"
    if kind != "captcha" or True:
        assert "/dashboard" in g["what"]


# ── One answer ────────────────────────────────────────────────────────────────
def _check(key, status, guid=None):
    return {"key": key, "label": key, "status": status, "reason": None, "run_id": None, "guidance": guid}


def test_there_is_never_a_pass_without_the_reports_verdict():
    done = [_check("ui", "done"), _check("api", "done")]
    assert guidance.answer(done, None, True)["state"] == "checking"
    assert guidance.answer(done, "pass", True)["state"] == "pass"
    missing = [_check("ui", "done"), _check("api", "blocked", guidance.explain("api", "blocked", "Needs sandbox or live URL"))]
    a = guidance.answer(missing, None, True)
    assert a["state"] == "inconclusive" and "Server API" in a["headline"] and a["notTested"][0]["key"] == "api"


def test_the_most_urgent_thing_is_said_first():
    waiting = guidance.explain("ui", "needs-input", None, _run("needs-input", pause={"need": {"kind": "login", "path": "/", "reason": ""}}))
    checks = [_check("ui", "needs-input", waiting), _check("api", "done")]
    a = guidance.answer(checks, "pass", True)  # even a stale pass cannot hide a check that is waiting for you
    assert a["state"] == "waiting-you" and a["action"]["kind"] == "answer"
    assert guidance.answer([_check("ui", "running")], None, True)["state"] == "running"
    assert guidance.answer(checks, None, False)["state"] == "preparing"


def test_checks_that_do_not_apply_are_not_counted_as_missing():
    na = guidance.explain("api", "blocked", "Needs the backend's live URL")
    a = guidance.answer([_check("ui", "done"), _check("api", "blocked", na)], "pass", True)
    assert a["state"] == "pass" and "1 of 1" in a["headline"]


# ── On a real product, through the API ────────────────────────────────────────
def test_the_product_carries_the_answer_and_the_checklist(client):
    r = client.post("/api/v1/products/zip", files={"file": ("svc.zip", make_zip(APP), "application/zip")}, data={"name": "plain", "checks": "ui,api,performance", "ownerEmail": "o@example.com"})
    pid = r.json()["id"]
    wait_ready(client, pid)
    a = client.get(f"/api/v1/products/{pid}").json()["assessment"]
    assert a["answer"]["state"] in ("inconclusive", "checking", "nothing", "running", "preparing")
    assert a["answer"]["headline"]
    rows = {row["key"]: row for row in a["readiness"]}
    assert rows["source"]["state"] == "ok"
    for c in a["checks"]:
        if c["status"] not in ("done", "running"):
            assert c["guidance"] and c["guidance"]["what"] and c["guidance"]["fix"] is not None
    client.delete(f"/api/v1/products/{pid}")


def test_a_run_that_could_not_start_explains_itself_in_plain_words(client):
    from app.db import SessionLocal

    r = client.post("/api/v1/products/zip", files={"file": ("svc.zip", make_zip(APP), "application/zip")}, data={"name": "plainrun", "checks": "api", "ownerEmail": "o@example.com"})
    pid = r.json()["id"]
    wait_ready(client, pid)
    with SessionLocal() as db:
        run = TestRun(product_id=pid, capability="api", status="blocked", status_detail="No API spec found", target_url="http://127.0.0.1:9", options={}, owner_id="u")
        ok = TestRun(product_id=pid, capability="api", status="completed", target_url="http://127.0.0.1:9", options={}, owner_id="u")
        db.add_all([run, ok])
        db.commit()
        blocked_id, ok_id = run.id, ok.id
    g = client.get(f"/api/v1/test-runs/{blocked_id}").json()["guidance"]
    assert g["code"] == "no-api-spec" and g["action"]["kind"] == "target" and "API file" in g["why"]
    assert client.get(f"/api/v1/test-runs/{ok_id}").json()["guidance"] is None
    client.delete(f"/api/v1/products/{pid}")


# ── A finished check that could not test everything ───────────────────────────
LOGIN_PART = [{"name": "Needs a test login", "description": "No test login is set for this product. These pages ask for a password, so what is behind them was not tested: /dashboard"}]


def test_skipping_a_sign_in_says_only_public_pages_were_tested():
    g = guidance.explain("ui", "done", None, None, LOGIN_PART)
    assert g["code"] == "signed-in-not-tested" and g["result"] == "partial" and g["action"]["kind"] == "settings"
    assert "sign-in" in g["why"]
    other = guidance.explain("ui", "done", None, None, [{"name": "Page /x", "description": "could not be read"}])
    assert other["code"] == "partly-tested"
    assert guidance.explain("ui", "done", None, None, []) is None  # a clean finish needs no explanation


def test_a_partly_tested_check_is_never_counted_as_fully_tested():
    g = guidance.explain("ui", "done", None, None, LOGIN_PART)
    a = guidance.answer([_check("ui", "done", g), _check("api", "done")], None, True)
    assert a["state"] == "inconclusive" and "Screens and buttons" in a["headline"]
    assert [t["key"] for t in a["tested"]] == ["api"] and a["notTested"][0]["key"] == "ui"
    assert a["action"]["kind"] == "settings"
