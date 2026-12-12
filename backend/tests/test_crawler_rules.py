"""The crawler's own decisions: when a page is a wall only the owner can pass, and what it may click.
The crawler runs inside the browser container, so Playwright is replaced by an empty stand-in here."""

import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

from app.testing import needs_input
from app.testing.adapters import ui_adapter


@pytest.fixture(scope="module")
def crawler():
    stub = types.ModuleType("playwright.sync_api")
    stub.sync_playwright = lambda: None
    stub.Error = type("Error", (Exception,), {})
    saved = {k: sys.modules.get(k) for k in ("playwright", "playwright.sync_api")}
    sys.modules["playwright"], sys.modules["playwright.sync_api"] = types.ModuleType("playwright"), stub
    try:
        spec = importlib.util.spec_from_file_location("ui_crawler_under_test", ui_adapter.CRAWLER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


RULES = needs_input.crawler_rules()
EXPLORE = json.loads((Path(ui_adapter.__file__).resolve().parent.parent / "explore_rules.json").read_text(encoding="utf-8"))


def wall(crawler, *, found=None, status=200, requested="/dashboard", final="/dashboard", text="", kinds=None):
    return crawler.classify_wall(found or {}, status, requested, final, text, RULES, kinds)


# ── Walls ─────────────────────────────────────────────────────────────────────
def test_an_ordinary_page_is_not_a_wall(crawler):
    assert wall(crawler, text="Welcome to the shop. Browse our products.", found={"_links": 30}) is None


def test_being_sent_to_a_sign_in_page_is_a_wall(crawler):
    got = wall(crawler, found={"login": True}, requested="/dashboard", final="/login", text="Sign in")
    assert got["kind"] == "login" and "/dashboard sends you to a sign-in page (/login)" in got["reason"] and got["loginPath"] == "/login"


def test_the_login_page_opened_on_purpose_is_not_a_wall(crawler):
    assert wall(crawler, found={"login": True}, requested="/login", final="/login", text="Sign in") is None


def test_a_password_field_on_any_other_page_is_a_wall(crawler):
    got = wall(crawler, found={"login": True}, requested="/account", final="/account")
    assert got["kind"] == "login" and "asks for a password" in got["reason"]


@pytest.mark.parametrize("status", [401, 403])
def test_an_unauthorised_answer_is_a_wall(crawler, status):
    got = wall(crawler, status=status, text="")
    assert got["kind"] == "login" and str(status) in got["reason"]


def test_a_200_answer_is_not_a_login_wall(crawler):
    assert wall(crawler, status=200, text="Hello") is None and wall(crawler, status=404, text="not found") is None


def test_only_the_asked_kinds_are_considered(crawler):
    found = {"login": True}
    assert wall(crawler, found=found, requested="/a", final="/login", kinds=["captcha"]) is None
    assert wall(crawler, found=found, requested="/a", final="/login", kinds=["login"])["kind"] == "login"


def test_every_kind_in_the_rules_has_a_label_and_fields_so_the_owner_can_be_asked(crawler):
    for kind in RULES["order"]:
        assert kind in RULES["walls"]
        assert needs_input.fields_for(kind) is not None


# ── What the explorer may click ───────────────────────────────────────────────
def same_origin(url):
    return url.startswith("http://app.test")


def element(text, **kw):
    return {"tag": "button", "text": text, **kw}


def pick(crawler, elements, here="http://app.test/home"):
    return crawler.pick_candidates(elements, EXPLORE, here, same_origin)


@pytest.mark.parametrize("label", ["Log out", "Sign out", "Delete account", "Remove item", "Pay now", "Buy", "Place order", "Checkout", "Send message",
                                   "Submit", "Confirm", "Save changes", "Publish", "Share", "Invite", "Upload", "Download", "Reset password", "Cancel subscription", "Transfer funds", "Withdraw"])
def test_anything_that_could_change_data_or_log_out_is_left_alone(crawler, label):
    keep, left = pick(crawler, [element(label)])
    assert keep == [] and left and left[0]["why"] == "could change data, send something or log out"


@pytest.mark.parametrize("label", ["Dashboard", "Settings", "Reports", "Next", "Open menu", "Profile", "Help"])
def test_ordinary_controls_are_clicked(crawler, label):
    keep, left = pick(crawler, [element(label)])
    assert [k["text"] for k in keep] == [label] and left == []


def test_a_form_submit_is_never_clicked_even_with_a_harmless_label(crawler):
    keep, left = pick(crawler, [element("Continue", submits=True)])
    assert keep == [] and left == [{"text": "Continue", "why": "sends a form"}]


def test_a_link_to_another_site_is_left_alone_and_a_link_to_another_page_is_not_the_explorers_job(crawler):
    other = {"tag": "a", "text": "Partner", "href": "http://evil.test/x"}
    page = {"tag": "a", "text": "About", "href": "http://app.test/about"}
    same = {"tag": "a", "text": "Section", "href": "http://app.test/home#section"}
    keep, left = pick(crawler, [other, page, same])
    assert [k["text"] for k in keep] == ["Section"]
    assert left == [{"text": "Partner", "why": "goes to another site"}]


def test_disabled_empty_long_and_duplicate_controls_are_skipped(crawler):
    keep, _ = pick(crawler, [element("Open", disabled=True), element(""), element("x" * 200), element("Tab"), element("Tab"), element("Tab", tag="div")])
    assert [(k["tag"], k["text"]) for k in keep] == [("button", "Tab"), ("div", "Tab")]


def test_the_name_of_a_control_counts_too(crawler):
    keep, left = pick(crawler, [element("Go", name="delete-all")])
    assert keep == [] and left


def test_two_screens_with_the_same_words_and_controls_are_the_same(crawler):
    a = crawler.screen_signature("/x", "Hello   there\n friend", 3)
    assert a == crawler.screen_signature("/x", "Hello there friend", 3)
    assert a != crawler.screen_signature("/y", "Hello there friend", 3) and a != crawler.screen_signature("/x", "Hello there friend", 4)


@pytest.mark.parametrize("path", ["/files/report.pdf", "/img/logo.PNG", "/data/export.csv", "/a/archive.zip"])
def test_file_links_are_recognised_so_they_are_not_opened(crawler, path):
    assert crawler.FILES.search(path)


@pytest.mark.parametrize("path", ["/logout", "/account/delete", "/sign-out", "/cancel-order", "/users/remove"])
def test_state_changing_links_are_recognised_so_they_are_not_opened(crawler, path):
    assert crawler.STATEFUL.search(path)
