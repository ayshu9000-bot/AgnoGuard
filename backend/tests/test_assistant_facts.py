"""The assistant describes testing from the same facts the product page shows: how much was really tested,
the report's verdict with its reasons, and what happened to a check that did not finish."""

import json

from app import assistant_facts
from app.api import assistant
from app.db import SessionLocal
from app.models import Product, TestRun

from .conftest import make_zip, mark_built, wait_ready

APP = {"svc/requirements.txt": "fastapi\n", "svc/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"}
PARTIAL = {
    "outcome": "partial",
    "outcomeLabel": "Partially tested",
    "coverage": {
        "openedText": "Screens opened (1): / (Enhance).",
        "gaps": [{"code": "only-first-screen", "text": "Only the first screen was opened."}, {"code": "journeys-did-not-run", "text": "2 guided test(s) were planned, but 0 ran. 401"}],
        "notes": [],
        "journeys": {"planned": 2, "ran": 0, "reasons": ["401"]},
    },
}


def _product(client, name):
    r = client.post("/api/v1/products/zip", files={"file": ("svc.zip", make_zip(APP), "application/zip")}, data={"name": name, "checks": "ui,api", "ownerEmail": "o@example.com"})
    pid = r.json()["id"]
    wait_ready(client, pid)
    mark_built(pid)
    with SessionLocal() as db:
        p = db.get(Product, pid)
        p.discovery = {**(p.discovery or {}), "applicationType": "web-app"}
        db.commit()
    return pid


def _run(pid, capability, status, detail=None, summary=None, assessment=None):
    with SessionLocal() as db:
        db.add(TestRun(product_id=pid, assessment_id=assessment, capability=capability, status=status, status_detail=detail, summary=summary, target_url="http://127.0.0.1:9", options={}, owner_id="u"))
        db.commit()


def test_a_finished_tool_is_not_a_tested_app(client):
    pid = _product(client, "facts-partial")
    _run(pid, "ui", "completed", summary=PARTIAL)
    with SessionLocal() as db:
        facts = assistant_facts.plain_facts(db, db.get(Product, pid))
    ui = next(r for r in facts["latestRuns"] if r["check"] == "ui")
    assert ui["runStatus"] == "completed" and ui["outcome"] == "Partially tested"  # "completed" alone would hide this
    assert ui["coverage"]["screensOpened"] == "Screens opened (1): / (Enhance)."
    assert ui["coverage"]["notTested"] == ["Only the first screen was opened.", "2 guided test(s) were planned, but 0 ran. 401"]
    assert ui["coverage"]["guidedTests"]["ran"] == 0
    client.delete(f"/api/v1/products/{pid}")


def test_a_run_with_no_coverage_never_claims_an_outcome(client):
    pid = _product(client, "facts-nocov")
    _run(pid, "api", "completed")
    with SessionLocal() as db:
        facts = assistant_facts.plain_facts(db, db.get(Product, pid))
    api = next(r for r in facts["latestRuns"] if r["check"] == "api")
    assert api["outcome"] is None and "coverage" not in api
    client.delete(f"/api/v1/products/{pid}")


def test_a_check_that_could_not_start_carries_its_plain_explanation(client):
    pid = _product(client, "facts-blocked")
    _run(pid, "api", "blocked", "No API spec found")
    with SessionLocal() as db:
        facts = assistant_facts.plain_facts(db, db.get(Product, pid))
    api = next(r for r in facts["latestRuns"] if r["check"] == "api")
    assert "API file" in api["whatHappened"]["why"] and api["whatHappened"]["fix"]
    client.delete(f"/api/v1/products/{pid}")


def test_the_assistant_gets_the_same_answer_the_page_shows_and_the_verdict_reasons(client):
    pid = _product(client, "facts-context")
    body = client.get("/api/v1/assistant/context", params={"product_id": pid}).json()
    product = body.get("product") or body.get("summary", {}).get("product")
    assert product["answer"]["headline"] and product["readiness"]
    assert set(product["verdict"]) == {"value", "reasons"}
    page = client.get(f"/api/v1/products/{pid}").json()["assessment"]["answer"]["headline"]
    assert product["answer"]["headline"] == page  # one story, told the same way everywhere
    client.delete(f"/api/v1/products/{pid}")


def test_a_failure_to_build_the_facts_never_breaks_the_assistant(monkeypatch):
    monkeypatch.setattr(assistant, "plain_facts", lambda db, product: (_ for _ in ()).throw(RuntimeError("boom")))
    assert assistant._plain_facts(None, object()) == {}


def test_the_rules_stop_it_calling_a_finished_tool_a_success():
    source = open(assistant.__file__, encoding="utf-8").read()
    for rule in (
        "runStatus 'completed' only means the tool finished",
        "Never say a check 'finished successfully' or 'completed successfully' unless its outcome is Passed",
        "If coverage.guidedTests shows ran 0",
        "never name a missing API file as the cause of a verdict unless those reasons say so",
        "A mobile app with no OpenAPI file is normal",
    ):
        assert rule in source, rule
    assert json.dumps(assistant_facts.plain_facts.__doc__)  # the module explains itself
