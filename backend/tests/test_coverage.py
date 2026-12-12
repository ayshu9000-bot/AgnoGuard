"""A UI run that finishes is not a UI run that tested the app: one opened screen and guided tests that never ran
must read as partly tested, never as a pass. Outcomes are passed, failed, inconclusive or partially tested."""

import pytest

from app import guidance
from app.testing import coverage
from app.testing.adapters.base import ResultData

# What the real run of the hybrid app (run_f7183d6ff326) produced.
ONE_SCREEN = {
    "pages": [{"path": "/", "title": "Enhance", "status": 200, "links": 0, "forms": 0, "interactive": 7, "offers": ["Continue with Google", "Send code"]}],
    "skipped": {"overLimit": 0},
    "stoppedBy": "done",
}
AUTH_401 = "ModelAuthenticationError: status_code: 401, body: Missing Authentication header"
IDLE_JOURNEYS = [
    {"name": "Request OTP sign in", "steps": [], "engine": "browser-use", "agent": {"status": "error", "steps": 0, "error": AUTH_401}, "end": "ai"},
    {"name": "Switch to password login", "steps": [], "engine": "browser-use", "agent": {"status": "error", "steps": 0, "error": AUTH_401}, "end": "ai"},
]


def R(name, status):
    return ResultData(name=name, status=status)


def test_the_real_one_screen_run_is_partly_tested_and_says_exactly_why():
    cov = coverage.build(ONE_SCREEN, IDLE_JOURNEYS, True, True, None, login_gap=False)
    assert cov["level"] == "partial"
    codes = [g["code"] for g in cov["gaps"]]
    assert codes == ["only-first-screen", "journeys-did-not-run"]
    text = " ".join(g["text"] for g in cov["gaps"])
    assert "7 buttons, links or fields" in text and "2 guided test(s) were planned, but 0 ran" in text and "401" in text
    assert cov["openedText"] == "Screens opened (1): / (Enhance)."
    results = [R("Page /", "passed"), R("Journey: a", "inconclusive"), R("Journey: b", "inconclusive")]
    cov_result = coverage.result(cov)
    assert cov_result.status == "inconclusive" and "Only part of the app was tested." in cov_result.description
    assert coverage.outcome([*results, cov_result], cov) == "partial"  # not "passed", though the tool finished


def test_a_real_pass_needs_every_screen_and_every_planned_test():
    two = {**ONE_SCREEN, "pages": [ONE_SCREEN["pages"][0], {"path": "/about", "title": "About", "status": 200, "links": 1, "interactive": 2}]}
    ran = [{"name": "j", "steps": [{"n": 1}], "engine": "agnoguard", "end": "done"}]
    cov = coverage.build(two, ran, True, True, None, False)
    assert cov["gaps"] == [] and cov["level"] == "full"
    results = [R("Page /", "passed"), R("Page /about", "passed"), R("Journey: j", "passed"), coverage.result(cov)]
    assert coverage.outcome(results, cov) == "passed"


def test_a_page_with_nothing_to_click_is_not_called_partial():
    only = {"pages": [{"path": "/", "title": "Hello", "status": 200, "links": 0, "interactive": 0}], "skipped": {}, "stoppedBy": "done"}
    assert coverage.build(only, [], False, False, None, False)["gaps"] == []


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (["passed", "passed"], "passed"),
        (["passed", "failed"], "failed"),
        (["failed", "inconclusive"], "failed"),
        (["inconclusive", "blocked"], "inconclusive"),  # nothing was decided
        (["passed", "blocked"], "partial"),
        (["passed", "inconclusive"], "partial"),
        (["passed", "error"], "failed"),
    ],
)
def test_the_four_outcomes(statuses, expected):
    full = coverage.build({"pages": [], "skipped": {}}, [], False, False, None, False)
    assert coverage.outcome([R(f"r{i}", s) for i, s in enumerate(statuses)], full) == expected


def test_a_sign_in_the_crawler_could_not_pass_is_a_gap():
    cov = coverage.build(ONE_SCREEN, [], False, False, None, login_gap=True)
    assert "signed-in-not-tested" in [g["code"] for g in cov["gaps"]]


def test_guided_tests_switched_off_or_unconfigured_say_why():
    cov = coverage.build(ONE_SCREEN, [], True, False, "No AI key in backend/.env, so no journeys were run.", False)
    assert any(g["code"] == "journeys-off" and "No AI key" in g["text"] for g in cov["gaps"])


def test_screens_found_but_not_opened_are_counted():
    data = {**ONE_SCREEN, "stoppedBy": "maxPages", "skipped": {"overLimit": 4}}
    cov = coverage.build(data, [], False, False, None, False)
    assert any(g["code"] == "pages-over-limit" and "4 more screen(s)" in g["text"] and "page limit" in g["text"] for g in cov["gaps"])


def test_the_check_explains_what_was_not_tested_in_the_coverage_words():
    cov = coverage.build(ONE_SCREEN, IDLE_JOURNEYS, True, True, None, False)
    parts = [
        {"name": "Journey: Request OTP sign in", "description": "Goal: x The AI model couldn't be used."},
        {"name": "Coverage", "description": coverage.result(cov).description.replace("\n- ", " ")},
    ]
    g = guidance.explain("ui", "done", None, None, parts)
    assert g["code"] == "ui-partly-tested" and g["result"] == "partial"
    assert "7 buttons, links or fields" in g["why"] and "guided test" in g["why"]
    assert "Goal: x" not in g["why"]  # the coverage record already says it all
    a = guidance.answer([{"key": "ui", "label": "ui", "status": "done", "reason": None, "run_id": "r", "guidance": g}], None, True)
    assert a["state"] == "inconclusive" and a["tested"] == [] and a["notTested"][0]["key"] == "ui"


def test_the_outcome_words_are_in_the_catalog():
    words = guidance.catalog()["coverage"]["outcomes"]
    assert words == {"passed": "Passed", "failed": "Failed", "inconclusive": "Inconclusive", "partial": "Partially tested"}


# ── After exploring a single-page app ─────────────────────────────────────────
def test_a_single_page_app_that_was_explored_is_no_longer_called_one_screen():
    pages = [ONE_SCREEN["pages"][0], {"path": "/ › Orders", "title": "Enhance", "status": None, "links": 0, "interactive": 3}]
    data = {**ONE_SCREEN, "pages": pages, "explored": True, "explore": {"clicked": 4, "candidates": 4, "newScreens": 1, "left": 0, "leftAlone": [{"text": "Log out", "why": "could change data, send something or log out"}]}}
    cov = coverage.build(data, [], False, False, None, False)
    assert cov["gaps"] == [] and cov["level"] == "full"
    assert "We clicked 4 button(s) or link(s) and found 1 new screen(s)." in cov["notes"]
    assert any("Left alone on purpose" in n and "Log out" in n for n in cov["notes"])  # said, but not counted as a gap
    assert "Screens opened (2)" in cov["openedText"] and "/ › Orders" in cov["openedText"]
    assert "Left alone on purpose" in coverage.result(cov).description


def test_clicks_that_ran_out_are_a_gap_with_a_number():
    data = {**ONE_SCREEN, "explored": True, "explore": {"clicked": 25, "candidates": 40, "newScreens": 6, "left": 15, "leftAlone": []}}
    cov = coverage.build(data, [], False, False, None, False)
    assert [g["text"] for g in cov["gaps"]] == ["15 more button(s) or link(s) were not opened, because the click limit ended the crawl."]
    assert cov["level"] == "partial"


def test_exploring_that_found_nothing_new_is_not_a_gap_but_one_unexplored_screen_still_is():
    done = {**ONE_SCREEN, "explored": True, "explore": {"clicked": 7, "candidates": 7, "newScreens": 0, "left": 0, "leftAlone": []}}
    assert coverage.build(done, [], False, False, None, False)["gaps"] == []
    assert [g["code"] for g in coverage.build(ONE_SCREEN, [], False, False, None, False)["gaps"]] == ["only-first-screen"]


def test_one_screen_with_a_link_to_another_site_is_still_one_unexplored_screen():
    page = {**ONE_SCREEN["pages"][0], "links": 1}  # the only link leaves the site, so nothing else could be crawled
    cov = coverage.build({**ONE_SCREEN, "pages": [page]}, [], False, False, None, False)
    assert [g["code"] for g in cov["gaps"]] == ["only-first-screen"]
