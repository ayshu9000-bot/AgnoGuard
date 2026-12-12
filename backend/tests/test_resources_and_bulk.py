"""Memory limits for host-side tools, and the list pages' bulk loading."""

import sys
import threading
import time

import pytest
from sqlalchemy import event

from app.config import settings
from app.db import engine
from app.testing import resources
from app.testing.adapters.base import run_process

from .conftest import SAMPLE_APP, make_zip, wait_ready
from .test_needs_input import _Site, _wait  # noqa: F401 - the stand-in browser step
from app.testing.service import ADAPTERS


# ── A tool that grows too large is stopped ────────────────────────────────────
_HOG = "import time\nx = bytearray(400 * 1024 * 1024)\nx[::4096] = b'1' * len(x[::4096])\ntime.sleep(60)\n"


def test_a_tool_over_the_memory_limit_is_stopped_and_says_so(tmp_path):
    log = tmp_path / "log.txt"
    result = run_process([sys.executable, "-c", _HOG], tmp_path, log, 40, lambda: False, memory_limit_mb=150)
    assert result.out_of_memory and result.exit_code is None and result.seconds < 30
    assert "more than the 150 MB limit" in log.read_text(encoding="utf-8")


def test_a_small_tool_finishes_normally(tmp_path):
    result = run_process([sys.executable, "-c", "print('ok')"], tmp_path, tmp_path / "log.txt", 20, lambda: False, memory_limit_mb=500)
    assert result.exit_code == 0 and not result.out_of_memory


def test_a_limit_of_zero_means_no_limit(tmp_path):
    result = run_process([sys.executable, "-c", "x = bytearray(200 * 1024 * 1024); print(len(x))"], tmp_path, tmp_path / "log.txt", 20, lambda: False, memory_limit_mb=0)
    assert result.exit_code == 0 and not result.out_of_memory


def test_tree_memory_counts_the_process_and_is_none_when_it_is_gone():
    import os

    assert resources.tree_mb(os.getpid()) > 10
    assert resources.tree_mb(2**22 + 12345) is None


# ── Waiting for memory and for a turn ─────────────────────────────────────────
def test_a_test_does_not_start_when_memory_is_short(monkeypatch):
    monkeypatch.setattr(resources, "free_mb", lambda: 100)
    monkeypatch.setattr(settings, "min_free_memory_mb", 800)
    messages = []
    with pytest.raises(resources.NotEnoughMemory, match="Only 100 MB"):
        resources.wait_for_memory(messages.append, lambda: False, patience_s=0.2, poll_s=0.05)
    assert messages == [] or "Waiting for free memory" in messages[0]


def test_a_test_starts_once_memory_is_free(monkeypatch):
    levels = iter([100, 100, 5000])
    monkeypatch.setattr(resources, "free_mb", lambda: next(levels))
    resources.wait_for_memory(lambda _m: None, lambda: False, patience_s=5, poll_s=0.01)


def test_cancelling_stops_the_wait(monkeypatch):
    monkeypatch.setattr(resources, "free_mb", lambda: 1)
    with pytest.raises(resources.NotEnoughMemory):
        resources.wait_for_memory(lambda _m: None, lambda: True, patience_s=30, poll_s=0.01)


def test_unknown_free_memory_does_not_block(monkeypatch):
    monkeypatch.setattr(resources, "free_mb", lambda: None)
    resources.wait_for_memory(lambda _m: None, lambda: False)


def test_heavy_tests_take_turns_and_light_ones_do_not(monkeypatch):
    monkeypatch.setattr(resources, "_slots", threading.BoundedSemaphore(1))
    monkeypatch.setattr(resources, "free_mb", lambda: None)
    order, waited = [], []

    def heavy(name, hold):
        with resources.run_slot("performance", waited.append, lambda: False):
            order.append(f"{name} in")
            time.sleep(hold)
            order.append(f"{name} out")

    first = threading.Thread(target=heavy, args=("a", 0.6))
    first.start()
    time.sleep(0.15)
    with resources.run_slot("api", waited.append, lambda: False):  # light: no waiting
        order.append("api in")
    second = threading.Thread(target=heavy, args=("b", 0.0))
    second.start()
    first.join()
    second.join()
    assert order == ["a in", "api in", "a out", "b in", "b out"]
    assert any("another heavy test" in m for m in waited)


# ── The whole run: no memory means blocked, never a pass ──────────────────────
def test_a_run_that_cannot_get_memory_is_blocked(client, monkeypatch):
    from app import assessments
    from app.db import SessionLocal
    from app.jobs import enqueue
    from app.models import Product, TestRun

    from .conftest import mark_built

    site = _Site()

    def refuse(progress, should_cancel, **_):
        raise resources.NotEnoughMemory("Only 10 MB of memory is free (at least 800 MB is needed).")

    monkeypatch.setattr(resources, "wait_for_memory", refuse)
    monkeypatch.setitem(ADAPTERS, "ui", site)
    r = client.post("/api/v1/products/zip", files={"file": ("svc.zip", make_zip(SAMPLE_APP), "application/zip")}, data={"name": "lowmem", "checks": "ui", "ownerEmail": "o@example.com"})
    pid = r.json()["id"]
    wait_ready(client, pid)
    mark_built(pid)
    with SessionLocal() as db:
        product = db.get(Product, pid)
        product.discovery = {**(product.discovery or {}), "applicationType": "web-app"}
        db.commit()
        run = TestRun(product_id=pid, assessment_id=assessments.latest(db, pid).id, capability="ui", target_url="http://127.0.0.1:9", options={}, owner_id="usr_test", status="queued")
        db.add(run)
        db.commit()
        enqueue(db, "testing.run", "usr_test", pid, {"runId": run.id})
        run_id = run.id
    body = _wait(client, run_id, {"blocked", "completed", "error", "needs-input"})
    assert body["status"] == "blocked" and "MB of memory" in (body["statusDetail"] or body.get("status_detail") or "")
    assert site.calls == []  # the check never started
    assert not any(r["status"] == "passed" for r in body["results"])
    client.delete(f"/api/v1/products/{pid}")


# ── The list pages load in bulk, with the same answers ────────────────────────
def _queries():
    count = [0]

    def hook(*_a):
        count[0] += 1

    event.listen(engine, "before_cursor_execute", hook)
    return count, lambda: event.remove(engine, "before_cursor_execute", hook)


@pytest.fixture
def five_products(client):
    ids = []
    for i in range(5):
        r = client.post("/api/v1/products/zip", files={"file": ("a.zip", make_zip(SAMPLE_APP), "application/zip")},
                        data={"name": f"bulk{i}", "environment": "staging", "riskTier": "tier_2", "checks": "security", "ownerEmail": "o@example.com"})
        ids.append(r.json()["id"])
        wait_ready(client, r.json()["id"])
    yield ids
    for pid in ids:
        client.delete(f"/api/v1/products/{pid}")


def test_the_product_list_matches_each_product_and_uses_few_queries(client, five_products):
    count, stop = _queries()
    listed = client.get("/api/v1/products").json()["items"]
    stop()
    assert count[0] <= 12, f"{count[0]} queries for 5 products"
    by_id = {p["id"]: p for p in listed}
    for pid in five_products:
        one = client.get(f"/api/v1/products/{pid}").json()
        assert by_id[pid]["assessment"] == one["assessment"] and by_id[pid]["sandbox"] == one["sandbox"]


def test_the_assessment_list_uses_few_queries(client, five_products):
    count, stop = _queries()
    items = client.get("/api/v1/assessments").json()["items"]
    stop()
    assert len(items) >= 5 and count[0] <= 12, f"{count[0]} queries"


def test_bulk_data_does_not_outlive_the_request(client, five_products):
    from app.db import SessionLocal

    client.get("/api/v1/products")
    with SessionLocal() as db:
        assert "bulk" not in db.info
