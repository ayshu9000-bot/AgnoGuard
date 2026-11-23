"""Phase 11: the policy verdict (fixed rules, no AI), the report (HTML + PDF) and the orchestration
around them: reports build when an assessment settles, "Finish now", and the per-check time limit."""

import time
from datetime import timedelta
from types import SimpleNamespace as NS

import pytest

from app import policy, reports
from app.config import settings

from .conftest import SAMPLE_APP, make_zip, signed_in, wait_ready, wait_run


# ── The policy: fixed rules ──────────────────────────────────────────────────
def _run(status="completed", detail=None):
    return NS(id="run_000000000001", status=status, status_detail=detail)


def _res(status, severity=None):
    return NS(status=status, severity=severity)


def _check(results, state="done", run=None, fail_at="high", key="api"):
    return policy.evaluate_check(key, key.upper(), state, None, run if run is not None else _run(), results, fail_at)


def test_clean_results_pass():
    c = _check([_res("passed"), _res("passed")])
    assert c.outcome == "passed"
    assert policy.decide([c], "high").verdict == "pass"


def test_high_finding_fails_and_lower_ones_only_warn():
    assert _check([_res("passed"), _res("failed", "high")]).outcome == "failed"
    assert _check([_res("failed", "critical")]).outcome == "failed"
    warn = _check([_res("passed"), _res("failed", "medium"), _res("failed", "low")])
    assert (warn.outcome, warn.warnings, warn.blocking) == ("passed", 2, 0)
    # The fail level is a setting: at "medium", the same results fail.
    assert _check([_res("passed"), _res("failed", "medium")], fail_at="medium").outcome == "failed"


def test_unknown_severity_counts_as_high():
    assert _check([_res("failed", None)]).outcome == "failed"
    assert _check([_res("failed", "bogus")]).outcome == "failed"


def test_nothing_unfinished_ever_passes():
    # Tool error, blocked or cancelled runs: not tested (no results) or incomplete (some results).
    for status in ("error", "blocked", "cancelled"):
        assert _check([], run=_run(status)).outcome == "not-tested"
        assert _check([_res("passed")], run=_run(status)).outcome == "incomplete"
    # Undecided results keep a completed run from passing.
    for status in ("error", "blocked", "inconclusive"):
        assert _check([_res("passed"), _res(status)]).outcome == "incomplete"
    # A completed run with nothing in it proves nothing.
    assert _check([]).outcome == "incomplete"
    assert _check([_res("skipped")]).outcome == "incomplete"
    # Never ran.
    assert policy.evaluate_check("ui", "UI", "blocked", "Needs sandbox or live URL", None, [], "high").outcome == "not-tested"
    # One open check makes the whole verdict inconclusive, never pass.
    good, bad = _check([_res("passed")]), _check([], run=_run("error"))
    assert policy.decide([good, bad], "high").verdict == "inconclusive"


def test_a_definite_finding_fails_even_if_the_run_broke():
    c = _check([_res("failed", "critical")], run=_run("error"))
    assert c.outcome == "failed"
    assert policy.decide([c, _check([], run=_run("blocked"))], "high").verdict == "fail"


def test_skipped_parts_dont_block_but_skipped_checks_never_count():
    # Optional parts that didn't apply (e.g. no AI key for journeys) are listed, not failures.
    assert _check([_res("passed"), _res("skipped"), _res("unsupported")]).outcome == "passed"
    na = policy.evaluate_check("ui", "UI", "skipped", "No web UI", None, [], "high")
    assert na.outcome == "not-applicable"
    r = policy.decide([_check([_res("passed")]), na], "high")
    assert r.verdict == "pass" and any("Not applicable: UI (No web UI)" in x for x in r.reasons)
    # Only not-applicable checks: nothing was proven.
    assert policy.decide([na], "high").verdict == "inconclusive"


def test_when_an_assessment_has_settled():
    info = lambda *states: {"checks": [{"status": s, "run_id": None} for s in states]}  # noqa: E731
    assert reports.settled(info("done", "skipped", "failed", "cancelled"), stopped=False)
    assert not reports.settled(info("done", "ready"), stopped=False)  # a check still to run
    assert not reports.settled(info("done", "waiting"), stopped=False)  # sandbox still building
    # Blocked waits for the user (start Docker, start the sandbox) ...
    assert not reports.settled(info("done", "blocked"), stopped=False)
    # ... unless the app's build failed: only a code change helps.
    assert reports.settled(info("done", "blocked"), stopped=False, build_failed=True)
    # "Finish now": everything but a running check counts as ended.
    assert reports.settled(info("ready", "blocked", "waiting"), stopped=True)
    assert not reports.settled(info("running"), stopped=True)


def test_a_failed_build_is_named_in_the_report(client):
    from app.db import SessionLocal
    from app.models import Assessment, Product, Sandbox

    pid = _product(client, "api", None)
    with SessionLocal() as db:
        db.add(Sandbox(product_id=pid, status="failed", detail="Can't read the app's start command"))
        db.commit()
        product = db.get(Product, pid)
        data = reports.collect(db, product, db.get(Assessment, client.get(f"/api/v1/products/{pid}").json()["assessment"]["id"]))
    assert data["verdict"] == "inconclusive"
    assert data["reasons"] == ["API was not tested: The app couldn't be built: Can't read the app's start command."]
    client.delete(f"/api/v1/products/{pid}")


# ── The report: escaped, redacted, complete ──────────────────────────────────
def _data(**over):
    d = {
        "product": {"name": "Shop", "source": "https://github.com/o/r", "ref": "main", "id": "prd_x"},
        "assessment": {"id": "asm_000000000001", "created": "2026-11-23T10:00:00+00:00", "ownerEmail": "o@example.com"},
        "verdict": "fail", "reasons": ["API failed: 1 finding at high or above."], "failAt": "high", "rules": list(policy.RULES),
        "checks": [{"key": "api", "label": "API", "outcome": "failed", "why": "1 finding", "runId": "run_000000000001", "blocking": 1,
                    "warnings": 0, "counts": {"failed": 1}, "tool": "schemathesis 4.33.4", "target": "http://x", "started": None, "seconds": 12, "summary": [("Operations", "3")]}],
        "findings": [{"severity": "high", "blocking": True, "check": "API", "name": "<script>alert(1)</script>", "code": "ST101",
                      "description": "Bearer abcdefghijklmnop", "expected": None, "actual": None, "reproduction": "curl -H 'Authorization: x' http://x"}],
        "findingCounts": {"critical": 0, "high": 1, "medium": 0, "low": 0, "info": 0},
        "gaps": [], "evidence": [{"check": "API", "runId": "run_000000000001", "name": "report.json", "label": "Report", "bytes": 10, "sha256": "ab" * 32}],
    }  # fmt: skip
    d.update(over)
    return d


def test_report_html_is_escaped_and_lists_evidence():
    from datetime import UTC, datetime

    page = reports.render_html(_data(), 2, datetime(2026, 11, 23, tzinfo=UTC))
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "FAIL" in page and "ab" * 32 in page and "report v2" in page
    assert "default-src 'none'" in page  # the page itself forbids scripts and network too
    assert "not AI" in page


def test_redaction_never_breaks_the_page():
    """Found live: redacting the finished HTML let an `Authorization:` pattern run past an escaped
    quote and swallow the rest of the page. Fields are redacted as plain text instead."""
    from datetime import UTC, datetime

    hidden = ["s3cr3t-value-123"]
    repro = reports.clean("curl -X POST -H 'Authorization: Bearer abcdefghijkl' -d '{\"k\": \"s3cr3t-value-123\"}' http://x", hidden)
    assert "abcdefghijkl" not in repro and "s3cr3t-value-123" not in repro and "http://x" in repro
    d = _data(gaps=[{"check": "UI", "name": "Journey", "status": "inconclusive", "why": "No credit"}])
    d["findings"][0]["reproduction"] = repro
    page = reports.finish_page(reports.render_html(d, 1, datetime.now(UTC)), hidden)
    for heading in ("<h2>Findings (1)</h2>", "<h2>Not covered (1)</h2>", "<h2>Evidence (1)</h2>", "<h2>Policy</h2>"):
        assert heading in page
    assert page.endswith("</html>")
    # Exact secret values are still removed from the finished page, raw or HTML-escaped.
    assert "a&b<c>" not in reports.finish_page("x a&amp;b&lt;c&gt; y a&b<c>", ["a&b<c>"]).replace("[REDACTED]", "")
    assert "a&amp;b&lt;c&gt;" not in reports.finish_page("x a&amp;b&lt;c&gt; y", ["a&b<c>"])


def test_pdf_printer_is_locked_down():
    args = reports.pdf_args("agnoguard-pdf-test")
    joined = " ".join(args)
    for flag in ("--network none", "--cap-drop ALL", "--security-opt no-new-privileges", "--user pwuser", "--rm"):
        assert flag in joined
    assert "--mount" not in args and "-v" not in args and "--volume" not in args
    assert "java_script_enabled=False" in reports._PDF_SCRIPT and "route.abort()" in reports._PDF_SCRIPT


# ── Through the API ──────────────────────────────────────────────────────────
def _product(client, checks: str, target: str | None) -> str:
    pid = client.post(
        "/api/v1/products/zip",
        files={"file": ("p.zip", make_zip(SAMPLE_APP), "application/zip")},
        data={"name": "Report target", "checks": checks, "ownerEmail": "owner@example.com"},
    ).json()["id"]
    assert wait_ready(client, pid)["status"] == "ready"
    if target:
        r = client.put(f"/api/v1/products/{pid}/target", json={"url": target, "environment": "staging", "authorized": True})
        assert r.status_code == 200, r.text
    return pid


def _wait_report(client, pid, timeout=60) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        a = client.get(f"/api/v1/products/{pid}").json()["assessment"]
        if a["report"] and a["report"]["status"] in ("done", "failed"):
            return a
        time.sleep(0.3)
    raise AssertionError("report was not built")


def test_report_is_built_when_the_checks_finish(client, buggy_url):
    pid = _product(client, "api", buggy_url)
    assert client.get(f"/api/v1/products/{pid}").json()["assessment"]["report"] is None  # ready, not run: not settled

    run_id = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "api", "options": {"maxSeconds": 20, "seed": 7}}).json()["id"]
    run = wait_run(client, run_id)
    a = _wait_report(client, pid)
    rep = a["report"]
    assert rep["status"] == "done" and rep["current"] is True
    # The buggy API has a crash (critical): fixed rules make it FAIL.
    assert rep["verdict"] == a["verdict"] == "fail", rep
    assert a["next"]["message"].startswith("FAIL.") and a["next"]["tone"] == "danger"
    assert next(s for s in a["steps"] if s["key"] == "report") == {"key": "report", "label": "Report", "status": "done", "detail": "FAIL"}
    assert [f["kind"] for f in rep["files"]] == ["html"]  # PDFs are off in tests

    page = client.get(f"/api/v1/reports/{rep['id']}/html")
    assert page.status_code == 200
    assert "sandbox" in page.headers["content-security-policy"] and page.headers["x-content-type-options"] == "nosniff"
    for art in run["artifacts"]:  # every stored file is listed with its hash
        assert art["sha256"] in page.text
    assert client.get(f"/api/v1/reports/{rep['id']}/pdf").status_code == 404
    import hashlib

    assert hashlib.sha256(page.content).hexdigest() == rep["files"][0]["sha256"]

    # Same results: no new report. A new run clears the verdict until the next report.
    assert reports.maybe_build(*_db_product(pid), "test") is None
    rerun = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "api", "options": {"maxSeconds": 20, "seed": 7}}).json()["id"]
    assert client.get(f"/api/v1/products/{pid}").json()["assessment"]["verdict"] is None
    wait_run(client, rerun)
    a = _wait_report(client, pid)
    deadline = time.time() + 30
    while a["report"]["version"] < 2 and time.time() < deadline:
        time.sleep(0.3)
        a = _wait_report(client, pid)
    assert a["report"]["version"] == 2 and a["verdict"] == "fail"
    client.delete(f"/api/v1/products/{pid}")
    assert not (reports.reports_root() / a["id"]).exists()


def _db_product(pid):
    from app.db import SessionLocal
    from app.models import Product

    db = SessionLocal()
    return db, db.get(Product, pid)


def test_finish_now_reports_unrun_checks_as_not_tested(client, buggy_url):
    pid = _product(client, "api,performance", buggy_url)
    viewer = signed_in(client, "viewer")
    aid = client.get(f"/api/v1/products/{pid}").json()["assessment"]["id"]
    assert viewer.post(f"/api/v1/assessments/{aid}/finish").status_code == 403

    body = client.post(f"/api/v1/assessments/{aid}/finish")
    assert body.status_code == 200, body.text
    a = _wait_report(client, pid)
    assert a["stopped"] is True and a["status"] == "complete"
    assert a["verdict"] == "inconclusive"
    assert any("API was not tested" in r for r in a["report"]["reasons"]), a["report"]["reasons"]
    assert next(s for s in a["steps"] if s["key"] == "test")["detail"] == "Finished early"
    assert client.post(f"/api/v1/assessments/{aid}/finish").status_code == 409

    # Nothing starts by itself any more, even with auto-run on.
    from app.testing import service as testing

    db, product = _db_product(pid)
    old = settings.auto_run_checks
    settings.auto_run_checks = True
    try:
        assert testing.autorun(db, product, "test") is None
    finally:
        settings.auto_run_checks = old
        db.close()

    # A report can be built again by hand; it keeps the same verdict.
    assert client.post(f"/api/v1/assessments/{aid}/report").status_code == 200
    a = _wait_report(client, pid)
    deadline = time.time() + 30
    while a["report"]["version"] < 2 and time.time() < deadline:
        time.sleep(0.3)
        a = _wait_report(client, pid)
    assert a["report"]["version"] == 2 and a["verdict"] == "inconclusive"
    client.delete(f"/api/v1/products/{pid}")


def test_finish_now_while_a_check_runs_waits_for_it(client, buggy_url):
    pid = _product(client, "api", buggy_url)
    run_id = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "api", "options": {"maxSeconds": 120, "seed": 7}}).json()["id"]
    aid = client.get(f"/api/v1/products/{pid}").json()["assessment"]["id"]
    time.sleep(2)
    assert client.post(f"/api/v1/assessments/{aid}/finish").status_code == 200
    assert wait_run(client, run_id)["status"] == "cancelled"
    a = _wait_report(client, pid)
    assert a["verdict"] in ("inconclusive", "fail")  # a crash found before the stop still counts
    assert a["verdict"] != "pass"
    client.delete(f"/api/v1/products/{pid}")


def test_overdue_runs_are_told_to_stop(client, monkeypatch):
    from app.db import SessionLocal
    from app.models import Job, TestRun, utcnow
    from app.testing import service as testing

    pid = _product(client, "api", None)
    with SessionLocal() as db:
        job = Job(type="noop", owner_id="test", product_id=pid, status="running")
        db.add(job)
        db.commit()
        run = TestRun(product_id=pid, capability="api", status="running", target_url="http://x", owner_id="test", job_id=job.id,
                      started_at=utcnow() - timedelta(minutes=settings.check_timeout_minutes + 1))  # fmt: skip
        db.add(run)
        db.commit()
        run_id, job_id = run.id, job.id
    assert testing.stop_overdue_runs() == 1
    with SessionLocal() as db:
        assert db.get(Job, job_id).cancel_requested is True
        assert db.get(TestRun, run_id).status_detail == "Over the time limit · stopping"
        assert testing.stop_overdue_runs() == 0  # asked once
        r = db.get(TestRun, run_id)
        r.status, r.finished_at = "cancelled", utcnow()
        db.get(Job, job_id).status = "cancelled"
        db.commit()
    client.delete(f"/api/v1/products/{pid}")


# ── A real PDF from the real browser container ───────────────────────────────
def test_real_pdf_from_the_browser_container():
    from datetime import UTC, datetime

    from app.sandbox import docker

    if not docker.status()[0]:
        pytest.skip("Docker not available")
    page = reports.render_html(_data(), 1, datetime.now(UTC))
    pdf = reports.render_pdf(page)
    assert pdf.startswith(b"%PDF-") and len(pdf) > 5000
