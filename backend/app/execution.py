"""Live Execution: a stream of real events for one assessment, for Agent Studio.

Every event comes from stored data (runs, results, the report). Nothing is simulated. The stream
polls the database once a second, sends only what changed, and ends when the assessment has
finished and its report is built.
"""

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import assessments, policy
from .config import settings
from .db import SessionLocal
from .models import Assessment, Product, TestResult, TestRun

MAX_FINDINGS = 200
MAX_SECONDS = 3600
VERDICT_NODE = "verdict"

# What the Agent Studio's status vocabulary calls each assessment state.
_OVERALL = {"preparing": "planning", "running": "running", "needs-action": "awaiting_approval", "complete": "completed"}
_OUTCOME = {"passed": "completed", "failed": "failed", "incomplete": "inconclusive", "not-tested": "inconclusive", "not-applicable": "cancelled"}


def _latest_runs(db: Session, assessment: Assessment) -> dict[str, TestRun]:
    out: dict[str, TestRun] = {}
    for r in db.scalars(select(TestRun).where(TestRun.assessment_id == assessment.id).order_by(TestRun.created_at.desc())):
        out.setdefault(r.capability, r)
    return out


def snapshot(db: Session, product: Product, assessment: Assessment) -> dict[str, Any]:
    """Everything the stream can say about the assessment right now."""
    info = assessments.describe(db, product, assessment)
    runs = _latest_runs(db, assessment)
    steps = [s for s in info["workflow"] if s["enabled"]] or info["workflow"]
    nodes: dict[str, tuple[str, str | None]] = {}
    findings: dict[str, tuple[str, str, str]] = {}
    run_state: dict[str, tuple[str, str, str]] = {}
    for c in info["checks"]:
        run = runs.get(c["key"])
        if run is None:
            skipped = c["status"] == "skipped"
            nodes[c["key"]] = ("cancelled" if skipped else "pending", (f"Skipped · {c['reason']}" if skipped else c["reason"]))
            continue
        results = list(db.scalars(select(TestResult).where(TestResult.run_id == run.id)))
        if run.status in ("queued", "running"):
            nodes[c["key"]] = ("running", run.status_detail)
        else:
            cv = policy.evaluate_check(c["key"], c["label"], c["status"], c["reason"], run, results, settings.policy_fail_severity)
            nodes[c["key"]] = (_OUTCOME[cv.outcome], cv.why)
        run_state[run.id] = (c["key"], run.tool or c["key"], run.status)
        for r in results:
            if r.status == "failed" and len(findings) < MAX_FINDINGS:
                findings[r.id] = (c["key"], policy.severity_of(r.severity), r.name[:500])
    report = info["report"]
    nodes[VERDICT_NODE] = (
        "running" if report and report["status"] in ("waiting", "queued", "building") else "completed" if report and report["status"] == "done" else "pending",
        (info["verdict"] or "").upper() or None,
    )
    return {
        "status": _OVERALL[info["status"]],
        "verdict": info["verdict"],
        "message": info["next"]["message"] or None,
        "graph": {
            "nodes": [*({"id": s["capability"], "label": s["label"], "kind": "tool"} for s in steps), {"id": VERDICT_NODE, "label": "Verdict", "kind": "policy"}],
            "edges": [{"source": a["capability"], "target": b["capability"]} for a, b in zip(steps, steps[1:])] + [{"source": steps[-1]["capability"], "target": VERDICT_NODE}],
        },
        "nodes": nodes,
        "runs": run_state,
        "findings": findings,
        "done": info["status"] == "complete" and nodes[VERDICT_NODE][0] != "running" and bool(report and report["status"] in ("done", "failed")),
    }


def diff(prev: dict[str, Any] | None, cur: dict[str, Any], assessment_id: str, seq: int, now: str) -> list[dict[str, Any]]:
    """The events that tell a viewer how to get from `prev` to `cur`."""
    out: list[dict[str, Any]] = []

    def event(type_: str, **fields: Any) -> None:
        out.append({"type": type_, "id": f"e{seq + len(out)}", "ts": now, **{k: v for k, v in fields.items() if v is not None}})

    if prev is None:
        event("execution.started", assessmentId=assessment_id, graph=cur["graph"])
        prev = {"status": None, "verdict": None, "message": None, "nodes": {}, "runs": {}, "findings": {}}
    for node_id, (status, message) in cur["nodes"].items():
        if prev["nodes"].get(node_id, ("pending", None)) != (status, message):  # a node starts as pending
            event("node.status", nodeId=node_id, status=status, message=message)
    for run_id, (cap, tool, status) in cur["runs"].items():
        before = prev["runs"].get(run_id)
        if before is None:
            event("tool.started", nodeId=cap, callId=run_id, toolName=tool)
        if status not in ("queued", "running") and (before is None or before[2] in ("queued", "running")):
            event("tool.finished", callId=run_id, outcome="succeeded" if status == "completed" else "failed", error=None if status == "completed" else status)
    for finding_id, (cap, severity, title) in cur["findings"].items():
        if finding_id not in prev["findings"]:
            event("finding.recorded", nodeId=cap, findingId=finding_id, severity=severity, title=title)
    # Last: a viewer may stop listening once the status is final, so every node update of this
    # batch must already have been sent.
    if cur["status"] != prev["status"] or cur["verdict"] != prev["verdict"]:
        event("assessment.status", status=cur["status"], verdict=cur["verdict"], message=cur["message"])
    return out


def stream(assessment_id: str, poll_s: float = 1.0) -> Iterator[str]:
    """Server-Sent Events: one JSON event per `data:` line, until the assessment is done."""
    prev: dict[str, Any] | None = None
    seq, started = 0, time.monotonic()
    while time.monotonic() - started < MAX_SECONDS:
        with SessionLocal() as db:
            a = db.get(Assessment, assessment_id)
            p = db.get(Product, a.product_id) if a else None
            if a is None or p is None:
                return
            cur = snapshot(db, p, a)
        events = diff(prev, cur, assessment_id, seq, datetime.now(UTC).isoformat())
        seq += len(events)
        for e in events:
            yield f"data: {json.dumps(e)}\n\n"
        if not events:
            yield ": keep-alive\n\n"
        prev = cur
        if cur["done"]:
            return
        time.sleep(poll_s)
