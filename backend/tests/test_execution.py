"""Live Execution: events come from real stored data, only what changed, and the stream ends."""

import json

from app import execution

from .conftest import signed_in
from .test_workflows import _insert_run, _product, step

NOW = "2026-11-23T10:00:00+00:00"
GRAPH = {"nodes": [{"id": "api", "label": "API", "kind": "tool"}, {"id": "verdict", "label": "Verdict", "kind": "policy"}], "edges": [{"source": "api", "target": "verdict"}]}


def snap(**over):
    base = {"status": "running", "verdict": None, "message": None, "graph": GRAPH, "nodes": {"api": ("pending", None), "verdict": ("pending", None)}, "runs": {}, "findings": {}, "done": False}
    return {**base, **over}


def types(events):
    return [e["type"] for e in events]


# ── The diff ─────────────────────────────────────────────────────────────────
def test_the_first_snapshot_starts_the_execution():
    events = execution.diff(None, snap(), "asm_000000000001", 0, NOW)
    assert types(events) == ["execution.started", "assessment.status"]  # pending nodes need no event
    assert events[0]["graph"] == GRAPH and events[0]["assessmentId"] == "asm_000000000001"
    assert len({e["id"] for e in events}) == len(events)


def test_nothing_changed_means_no_events():
    s = snap()
    assert execution.diff(s, snap(), "asm_x", 5, NOW) == []


def test_a_run_starting_and_finishing_is_a_tool_call():
    before = snap()
    running = snap(nodes={"api": ("running", "Running"), "verdict": ("pending", None)}, runs={"run_1": ("api", "schemathesis", "running")})
    ev = execution.diff(before, running, "asm_x", 0, NOW)
    assert types(ev) == ["node.status", "tool.started"]
    assert ev[1]["toolName"] == "schemathesis" and ev[1]["callId"] == "run_1" and ev[1]["nodeId"] == "api"

    done = snap(nodes={"api": ("failed", "1 finding at high or above"), "verdict": ("pending", None)}, runs={"run_1": ("api", "schemathesis", "completed")}, findings={"res_1": ("api", "critical", "GET /x")})
    ev = execution.diff(running, done, "asm_x", 10, NOW)
    assert types(ev) == ["node.status", "tool.finished", "finding.recorded"]
    assert ev[1]["outcome"] == "succeeded"
    assert ev[2]["severity"] == "critical" and ev[2]["findingId"] == "res_1"
    assert execution.diff(done, done, "asm_x", 20, NOW) == []  # a finding is announced once


def test_a_run_that_errored_is_a_failed_tool_call():
    before = snap(runs={"run_1": ("api", "schemathesis", "running")})
    after = snap(runs={"run_1": ("api", "schemathesis", "error")})
    ev = execution.diff(before, after, "asm_x", 0, NOW)
    assert (ev[0]["type"], ev[0]["outcome"], ev[0]["error"]) == ("tool.finished", "failed", "error")


def test_the_verdict_is_reported_with_the_status():
    ev = execution.diff(snap(), snap(status="completed", verdict="fail"), "asm_x", 0, NOW)
    assert ev == [{"type": "assessment.status", "id": "e0", "ts": NOW, "status": "completed", "verdict": "fail"}]


def test_the_final_status_comes_after_the_node_updates():
    # A viewer stops listening once the status is final: the node results of the same batch must come first.
    done = snap(status="completed", verdict="fail", nodes={"api": ("failed", "1 finding"), "verdict": ("completed", "FAIL")})
    for prev in (None, snap()):
        ev = execution.diff(prev, done, "asm_x", 0, NOW)
        assert types(ev)[-1] == "assessment.status"
        assert {e["nodeId"]: e["status"] for e in ev if e["type"] == "node.status"} == {"api": "failed", "verdict": "completed"}


# ── From real data ───────────────────────────────────────────────────────────
def _snapshot(pid, aid):
    from app.db import SessionLocal
    from app.models import Assessment, Product

    with SessionLocal() as db:
        return execution.snapshot(db, db.get(Product, pid), db.get(Assessment, aid))


def test_the_snapshot_reads_real_runs_and_results(client):
    pid, aid = _product(client, "api,performance")
    s = _snapshot(pid, aid)
    assert [n["id"] for n in s["graph"]["nodes"]] == ["api", "performance", "verdict"]
    assert s["graph"]["edges"] == [{"source": "api", "target": "performance"}, {"source": "performance", "target": "verdict"}]
    assert s["nodes"]["api"][0] == "pending" and s["done"] is False

    _insert_run(aid, pid, "api", "completed", [("passed", None), ("failed", "critical")])
    s = _snapshot(pid, aid)
    assert s["nodes"]["api"][0] == "failed"  # the fixed rules say so, not the AI
    assert len(s["runs"]) == 1 and len(s["findings"]) == 1
    assert next(iter(s["findings"].values()))[1] == "critical"
    client.delete(f"/api/v1/products/{pid}")


def test_a_check_the_workflow_skipped_is_shown_as_skipped(client):
    pid, aid = _product(client, "api,performance")
    client.put(f"/api/v1/assessments/{aid}/workflow", json={"steps": [step("api"), step("performance", enabled=False)]})
    s = _snapshot(pid, aid)
    assert s["nodes"]["performance"] == ("cancelled", "Skipped · Turned off")
    # Turned-off checks aren't in the graph.
    assert [n["id"] for n in s["graph"]["nodes"]] == ["api", "verdict"]
    client.delete(f"/api/v1/products/{pid}")


# ── The endpoint ─────────────────────────────────────────────────────────────
def test_the_stream_needs_sign_in_and_a_real_assessment(app_client, client):
    assert app_client.get("/api/v1/assessments/asm_000000000001/events").status_code == 401
    assert client.get("/api/v1/assessments/asm_000000000000/events").status_code == 404


def test_the_stream_sends_real_events_and_ends(client):
    pid, aid = _product(client, "api")
    assert client.post(f"/api/v1/assessments/{aid}/finish").status_code == 200  # ends it: a report is built
    events = []
    with client.stream("GET", f"/api/v1/assessments/{aid}/events") as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():  # returns when the stream ends
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    assert events[0]["type"] == "execution.started"
    last = [e for e in events if e["type"] == "assessment.status"][-1]
    assert last["status"] == "completed" and last["verdict"] == "inconclusive"  # nothing ran: never a pass
    assert viewer_can_read(client, aid)
    client.delete(f"/api/v1/products/{pid}")


def viewer_can_read(client, aid) -> bool:
    viewer = signed_in(client, "viewer")
    with viewer.stream("GET", f"/api/v1/assessments/{aid}/events") as r:
        return r.status_code == 200
