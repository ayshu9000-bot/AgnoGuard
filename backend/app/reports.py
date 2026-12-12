"""Reports: the policy verdict, findings by severity, a summary per check and the evidence list.

A report is built on the job queue when an assessment settles (nothing running or waiting), and
again whenever its results change. Each version is kept, stored as HTML and PDF with SHA-256.
The PDF is printed by Chromium in the locked-down browser container: no network, no JavaScript.
Everything in a report is escaped and redacted; the verdict comes from policy.py only.
"""

import base64
import csv
import hashlib
import html
import io
import json
import logging
import re
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import assessments, audit, policy, product_settings
from .config import settings
from .jobs import enqueue, handler
from .models import AgentWorkflowRun, Assessment, Explanation, Product, Report, TestResult, TestRun, utcnow
from .testing import evidence
from .testing.redact import redact

log = logging.getLogger("agnoguard.reports")

_ASM_ID = re.compile(r"^asm_[0-9a-f]{12}$")
_ACTIVE = ("queued", "building")
MAX_DETAILED_FINDINGS = 300
MAX_FIELD = 2000
PDF_TIMEOUT_S = 120
PDF_PREFIX = "@@AGPDF "


# ── Storage ──────────────────────────────────────────────────────────────────
def reports_root() -> Path:
    return settings.data_dir / "reports"


def report_dir(assessment_id: str) -> Path:
    if not _ASM_ID.match(assessment_id):
        raise ValueError("Invalid assessment id")
    path = reports_root() / assessment_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def file_path(report: Report, kind: str) -> Path | None:
    entry = next((f for f in report.files if f["kind"] == kind), None)
    if entry is None:
        return None
    base = report_dir(report.assessment_id).resolve()
    path = (base / entry["name"]).resolve()
    return path if path.parent == base and path.is_file() else None


def remove_assessment(assessment_id: str) -> None:
    path = reports_root() / assessment_id
    if _ASM_ID.match(assessment_id) and path.exists():
        shutil.rmtree(path, ignore_errors=True)


# ── When to build ────────────────────────────────────────────────────────────
def latest(db: Session, assessment_id: str) -> Report | None:
    loaded = assessments.bulk(db)
    if loaded and assessment_id in loaded["assessment_ids"]:
        return loaded["report"].get(assessment_id)
    return db.scalars(select(Report).where(Report.assessment_id == assessment_id).order_by(Report.version.desc()).limit(1)).first()


def is_stopped(db: Session, assessment_id: str) -> bool:
    """A person ended this assessment with "Finish now": nothing more starts by itself."""
    return db.scalars(select(Report.id).where(Report.assessment_id == assessment_id, Report.stopped.is_(True)).limit(1)).first() is not None


def _latest_runs(db: Session, assessment: Assessment) -> dict[str, TestRun]:
    runs = db.scalars(select(TestRun).where(TestRun.assessment_id == assessment.id).order_by(TestRun.created_at.desc())).all()
    out: dict[str, TestRun] = {}
    for r in runs:
        out.setdefault(r.capability, r)
    return out


def fingerprint(db: Session, product: Product, assessment: Assessment) -> str:
    """What a report would be built from: each check's state and its latest run."""
    info = assessments.describe(db, product, assessment, with_report=False)
    runs = _latest_runs(db, assessment)
    parts = []
    for c in info["checks"]:
        r = runs.get(c["key"])
        ended = _utc(r.finished_at) if r else None  # SQLite drops the time zone on reload
        parts.append([c["key"], c["status"], c["reason"], r.id if r else None, r.status if r else None, ended.isoformat() if ended else None])
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


_FINISHED = {"done", "failed", "skipped", "cancelled"}


def settled(info: dict[str, Any], stopped: bool, build_failed: bool = False) -> bool:
    """Every check has an end state. Checks blocked because the app's build failed count as ended
    (only a code change helps). Other blocks (Docker not running, no sandbox started yet) wait for
    the user. After "Finish now", only running checks are waited for."""
    states = [c["status"] for c in info["checks"]]
    if "running" in states:
        return False
    if stopped:
        return True
    return all(s in _FINISHED or (s == "blocked" and build_failed) for s in states)


def maybe_build(db: Session, product: Product, user_id: str) -> Report | None:
    """Queue a report for the latest assessment if it has settled and its results changed."""
    if product.status != "ready":
        return None
    assessment = assessments.latest(db, product.id)
    if assessment is None:
        return None
    stopped = is_stopped(db, assessment.id)
    info = assessments.describe(db, product, assessment, with_report=False)
    build_failed = bool(product.sandbox and product.sandbox.status == "failed")
    if not settled(info, stopped, build_failed):
        return None
    fp = fingerprint(db, product, assessment)
    last = latest(db, assessment.id)
    if last is not None and last.status == "waiting":  # "Finish now" while a check was still running
        last.status, last.fingerprint = "queued", fp
        db.commit()
        _enqueue(db, last)
        return last
    if last is not None and last.fingerprint == fp and last.status in ("queued", "building", "done"):
        return None
    return _new_report(db, assessment, user_id, fp, stopped=stopped)


def maybe_build_safely(db: Session, product_id: str, user_id: str) -> None:
    """For hooks in other jobs: never let report building break the caller."""
    try:
        product = db.get(Product, product_id)
        if product is not None:
            maybe_build(db, product, user_id)
    except Exception:
        log.exception("Couldn't queue a report for %s", product_id)


def build_for_autonomous_safely(db: Session, product_id: str, assessment_id: str, user_id: str) -> Report | None:
    """Queue a report when an autonomous workflow completes (including mobile apps where web checks are blocked)."""
    try:
        product = db.get(Product, product_id)
        assessment = db.get(Assessment, assessment_id)
        if product is None or assessment is None:
            return None
        fp = fingerprint(db, product, assessment)
        last = latest(db, assessment.id)
        if last is not None and last.fingerprint == fp and last.status in ("queued", "building", "done"):
            return last
        return _new_report(db, assessment, user_id, fp, stopped=True)
    except Exception:
        log.exception("Couldn't queue autonomous report for %s", assessment_id)
        return None


def _new_report(db: Session, assessment: Assessment, user_id: str, fp: str, stopped: bool, status: str = "queued") -> Report:
    version = (db.scalar(select(func.max(Report.version)).where(Report.assessment_id == assessment.id)) or 0) + 1
    report = Report(assessment_id=assessment.id, product_id=assessment.product_id, version=version, status=status, fingerprint=fp, stopped=stopped, owner_id=user_id)
    db.add(report)
    db.commit()
    if status == "queued":
        _enqueue(db, report)
    return report


def _enqueue(db: Session, report: Report) -> None:
    job = enqueue(db, "report.build", report.owner_id, report.product_id, {"reportId": report.id})
    report.job_id = job.id
    db.commit()


class ReportRequestError(Exception):
    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


def finish(db: Session, product: Product, assessment: Assessment, user_id: str) -> Report:
    """"Finish now": cancel what is running, start nothing more, and build the report now.
    Checks that didn't run are reported as not tested, so the verdict can't be PASS for them."""
    from .testing.service import RunRequestError, cancel_run  # late import: testing imports this module

    if product.status != "ready":
        raise ReportRequestError("Wait until the source is analysed.")
    if is_stopped(db, assessment.id):
        raise ReportRequestError("This assessment is already finished.")
    active = db.scalars(select(TestRun).where(TestRun.assessment_id == assessment.id, TestRun.status.in_(("queued", "running")))).all()
    for run in active:
        try:
            cancel_run(db, run)
        except RunRequestError:
            pass  # finished meanwhile
    db.expire_all()
    still_running = db.scalars(select(TestRun.id).where(TestRun.assessment_id == assessment.id, TestRun.status.in_(("queued", "running")))).first()
    if still_running:  # built when the running check has stopped (see maybe_build)
        return _new_report(db, assessment, user_id, "", stopped=True, status="waiting")
    return _new_report(db, assessment, user_id, fingerprint(db, product, assessment), stopped=True)


def rebuild(db: Session, product: Product, assessment: Assessment, user_id: str) -> Report:
    last = latest(db, assessment.id)
    if last is not None and last.status in ("queued", "building", "waiting"):
        raise ReportRequestError("A report is already being built.")
    info = assessments.describe(db, product, assessment, with_report=False)
    if any(c["status"] == "running" for c in info["checks"]):
        raise ReportRequestError("Wait until the running check finishes.")
    return _new_report(db, assessment, user_id, fingerprint(db, product, assessment), stopped=is_stopped(db, assessment.id))


# ── Building ─────────────────────────────────────────────────────────────────
def _short(text: str | None, limit: int = MAX_FIELD) -> str | None:
    if not text:
        return None
    return text if len(text) <= limit else text[:limit] + " …"


def _scalars(summary: dict[str, Any] | None) -> list[tuple[str, str]]:
    """A run's summary as (label, value) pairs: numbers, text and yes/no only, at most 12."""
    out = []
    for k, v in (summary or {}).items():
        if isinstance(v, bool):
            v = "yes" if v else "no"
        if isinstance(v, (int, float, str)) and str(v) != "":
            label = re.sub(r"(?<!^)(?=[A-Z])", " ", k).replace("_", " ").lower().capitalize()
            out.append((label, str(v)[:120]))
    return out[:12]


def _utc(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def _hidden(db: Session, product_id: str) -> list[str]:
    """The product's secret values and test-login values: never in a report."""
    return product_settings.secret_values(db, product_id) + list(product_settings.values(db, product_id, "test").values())


def clean(text: str | None, hidden: list[str], limit: int = MAX_FIELD) -> str | None:
    """Redact one text field before it is escaped into HTML. (Patterns run on plain text only:
    on finished HTML a header pattern could run past escaped quotes and eat the page.)"""
    if not text:
        return None
    return _short(redact(product_settings.redact_known(text, hidden), limit=limit * 2), limit)


def collect(db: Session, product: Product, assessment: Assessment) -> dict[str, Any]:
    """Everything the report shows, from stored runs and results only, with every text redacted."""
    info = assessments.describe(db, product, assessment, with_report=False)
    runs = _latest_runs(db, assessment)
    fail_at = settings.policy_fail_severity
    hidden = _hidden(db, product.id)
    c_ = lambda text, limit=MAX_FIELD: clean(text, hidden, limit)  # noqa: E731
    verdicts, checks, findings, gaps, files, screenshots = [], [], [], [], [], []
    _IMG_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
    sb = product.sandbox
    for c in info["checks"]:
        if c["status"] == "blocked" and c["reason"] == "Needs sandbox or live URL" and sb and sb.status == "failed":
            c = {**c, "reason": f"The app couldn't be built: {sb.detail or 'see the sandbox logs'}"}  # name the real cause
        run = runs.get(c["key"]) if c["run_id"] else None
        results = db.scalars(select(TestResult).where(TestResult.run_id == run.id)).all() if run else []
        cv = policy.evaluate_check(c["key"], c["label"], c["status"], c["reason"], run, list(results), fail_at)
        verdicts.append(cv)
        started, ended = (_utc(run.started_at), _utc(run.finished_at)) if run else (None, None)
        checks.append({
            "key": c["key"], "label": c["label"], "outcome": cv.outcome, "why": cv.why, "runId": cv.run_id,
            "blocking": cv.blocking, "warnings": cv.warnings, "counts": cv.counts,
            "tool": f"{run.tool} {run.tool_version or ''}".strip() if run and run.tool else None,
            "target": c_(run.target_url, 300) if run else None,
            "started": started.isoformat() if started else None,
            "seconds": round((ended - started).total_seconds()) if started and ended else None,
            "summary": [(k, c_(v, 120)) for k, v in _scalars(run.summary if run else None)],
        })  # fmt: skip
        checks[-1]["why"] = c_(cv.why, 300)
        for r in results:
            if r.status == "failed":
                sev = policy.severity_of(r.severity)
                findings.append({
                    "severity": sev, "blocking": policy.at_or_above(sev, fail_at), "check": c["label"], "name": c_(r.name, 300),
                    "code": r.code, "description": c_(r.description), "expected": c_(r.expected, 600),
                    "actual": c_(r.actual, 600), "reproduction": c_(r.reproduction),
                })  # fmt: skip
            elif r.status in policy.UNDECIDED | policy.NOT_COVERED:
                gaps.append({"check": c["label"], "name": c_(r.name, 300), "status": r.status, "why": c_(r.description or r.error, 300)})
        for a in run.artifacts if run else []:
            files.append({"check": c["label"], "runId": run.id, **{k: a.get(k) for k in ("name", "label", "bytes", "sha256")}})
            fname = str(a.get("name") or "")
            ext = Path(fname).suffix.lower()
            if ext in _IMG_MIME and len(screenshots) < 24:
                img_path = evidence.artifact_path(run.id, fname)
                if img_path and img_path.is_file() and img_path.stat().st_size <= 1_500_000:
                    b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
                    screenshots.append({
                        "check": c["label"],
                        "label": c_(a.get("label") or fname, 160),
                        "name": fname,
                        "dataUri": f"data:{_IMG_MIME[ext]};base64,{b64}",
                    })

    # Merge any autonomous workflow findings not already represented in TestResult
    awr = db.scalars(
        select(AgentWorkflowRun).where(AgentWorkflowRun.assessment_id == assessment.id).order_by(AgentWorkflowRun.created_at.desc())  # type: ignore[union-attr]
    ).first()
    seen_titles = {f["name"].lower() for f in findings}
    for af in ((awr.state_summary or {}).get("findings") or []) if awr else []:
        if not isinstance(af, dict):
            continue
        title = c_(str(af.get("title") or ""), 300) or "Finding"
        if title.lower() in seen_titles:
            continue
        seen_titles.add(title.lower())
        sev = policy.severity_of(str(af.get("severity") or "medium"))
        findings.append({
            "severity": sev,
            "blocking": policy.at_or_above(sev, fail_at),
            "check": str(af.get("source") or "Workflow"),
            "name": title,
            "code": None,
            "description": c_(str(af.get("description") or "")),
            "expected": None,
            "actual": None,
            "reproduction": None,
        })

    # Collect AI explanations (intake, sandbox, assessment)
    explanations: list[dict[str, Any]] = []
    exp_rows = db.scalars(
        select(Explanation)
        .where(Explanation.product_id == product.id, Explanation.status == "done")
        .order_by(Explanation.created_at.desc())
    ).all()
    seen_subjects: set[str] = set()
    for ex in exp_rows:
        if ex.subject in seen_subjects or not isinstance(ex.content, dict):
            continue
        seen_subjects.add(ex.subject)
        explanations.append({
            "subject": ex.subject,
            "model": ex.model or "AI",
            "title": c_(ex.content.get("title"), 200),
            "cause": c_(ex.content.get("cause"), 1000),
            "evidence": c_(ex.content.get("evidence"), 400),
            "fix": [c_(str(fx), 300) for fx in (ex.content.get("fix") or [])[:5]],
        })

    result = policy.decide(verdicts, fail_at)
    result.reasons = [c_(r, 600) or "" for r in result.reasons]
    order = {s: i for i, s in enumerate(policy.SEVERITIES)}
    findings.sort(key=lambda f: (order[f["severity"]], f["check"], f["name"]))
    counts = {s: sum(1 for f in findings if f["severity"] == s) for s in policy.SEVERITIES}
    return {
        "product": {"name": c_(product.name, 120), "source": c_(product.repository_url, 300) or "ZIP upload", "ref": c_(product.repository_ref, 200), "id": product.id},
        "assessment": {"id": assessment.id, "created": _utc(assessment.created_at).isoformat(), "ownerEmail": assessment.owner_email},  # type: ignore[union-attr]
        "verdict": result.verdict,
        "reasons": result.reasons,
        "failAt": fail_at,
        "rules": list(policy.RULES),
        "checks": checks,
        "findings": findings,
        "findingCounts": counts,
        "gaps": gaps,
        "evidence": files,
        "screenshots": screenshots,
        "explanations": explanations,
        "qaMatrix": _qa_matrix(db, runs, hidden),
    }


_VERDICT_TEXT = {"pass": "PASS", "fail": "FAIL", "inconclusive": "INCONCLUSIVE"}
_OUTCOME_TEXT = {"passed": "Passed", "failed": "Failed", "incomplete": "Incomplete", "not-tested": "Not tested", "not-applicable": "Not applicable"}

_CSS = """
*{box-sizing:border-box}body{font:13px/1.5 -apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#1f2328;margin:0 auto;padding:32px;max-width:1040px;background:#fff}
h1{font-size:22px;margin:0}h2{font-size:15px;margin:28px 0 8px;padding-bottom:4px;border-bottom:1px solid #d0d7de}
.muted{color:#59636e}.meta{margin:4px 0 0;color:#59636e}
.verdict{margin:20px 0 4px;padding:14px 16px;border-radius:8px;border:1px solid}
.verdict b{font-size:20px;letter-spacing:.5px}.verdict ul{margin:6px 0 0;padding-left:18px}
.v-pass{background:#dafbe1;border-color:#4ac26b}.v-fail{background:#ffebe9;border-color:#ff8182}.v-inconclusive{background:#fff8c5;border-color:#d4a72c}
table{border-collapse:collapse;width:100%}th,td{text-align:left;vertical-align:top;padding:6px 8px;border-bottom:1px solid #d0d7de}
th{font-size:11px;text-transform:uppercase;letter-spacing:.4px;color:#59636e;font-weight:600}
.tag{display:inline-block;padding:0 6px;border-radius:10px;font-size:11px;font-weight:600;border:1px solid #d0d7de;white-space:nowrap}
.o-passed{background:#dafbe1}.o-failed{background:#ffebe9}.o-incomplete,.o-not-tested{background:#fff8c5}
.s-critical{background:#cf222e;color:#fff;border-color:#cf222e}.s-high{background:#ffebe9;color:#a40e26}.s-medium{background:#fff1e5;color:#953800}.s-low,.s-info{background:#f6f8fa}
.finding{border:1px solid #d0d7de;border-radius:6px;padding:8px 10px;margin:8px 0;break-inside:avoid}
.finding p{margin:4px 0}pre{white-space:pre-wrap;word-break:break-word;background:#f6f8fa;padding:6px 8px;border-radius:4px;margin:4px 0;font:11px/1.45 ui-monospace,Consolas,monospace}
.hash{font:10px ui-monospace,Consolas,monospace;word-break:break-all}dl{display:grid;grid-template-columns:max-content 1fr;gap:0 12px;margin:4px 0}dt{color:#59636e}dd{margin:0}
.shots{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;margin:10px 0}
.shot{border:1px solid #d0d7de;border-radius:6px;overflow:hidden;background:#f6f8fa;break-inside:avoid}
.shot img{display:block;width:100%;max-height:240px;object-fit:contain;background:#0d1117}
.shot figcaption{padding:6px 8px;font-size:11px;color:#59636e;border-top:1px solid #d0d7de}
.summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin:16px 0}
.card{border:1px solid #d0d7de;border-radius:8px;padding:12px 14px;break-inside:avoid}.card h3{margin:0 0 6px;font-size:13px}
.card p{margin:4px 0;display:flex;justify-content:space-between;gap:8px}
th{background:#f6f8fa}td{overflow-wrap:break-word}.tag,td:first-child{white-space:nowrap}
@media(max-width:700px){body{padding:16px}table{display:block;overflow-x:auto}}
footer{margin-top:32px;font-size:11px;color:#59636e}@media print{body{padding:0}h2{break-after:avoid}}
"""


def render_html(d: dict[str, Any], version: int, generated: datetime) -> str:
    e = lambda v: html.escape(str(v)) if v is not None else ""  # noqa: E731
    p, a = d["product"], d["assessment"]
    out = [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'>",
        "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:;\">",
        f"<title>AgnoGuard report · {e(p['name'])}</title><style>{_CSS}</style></head><body>",
        f"<h1>{e(p['name'])}</h1>",
        f"<p class='meta'>{e(p['source'])}{' · ' + e(p['ref']) if p['ref'] else ''}</p>",
        f"<p class='meta'>Assessment {e(a['id'])} · started {e(a['created'][:16].replace('T', ' '))} UTC · report v{version}, {e(generated.strftime('%Y-%m-%d %H:%M'))} UTC</p>",
        f"<div class='verdict v-{e(d['verdict'])}'><b>{_VERDICT_TEXT[d['verdict']]}</b><ul>",
        *[f"<li>{e(r)}</li>" for r in d["reasons"]],
        "</ul></div>",
        "<p class='muted'>Verdict from fixed rules, not AI. See Policy below.</p>",
    ]

    counts = d["findingCounts"]
    if any(counts.values()):
        out.append("<p>" + " ".join(f"<span class='tag s-{s}'>{counts[s]} {s}</span>" for s in policy.SEVERITIES if counts[s]) + "</p>")

    # One card per choice the owner made: Testing, Security testing, Deployment.
    out.append("<h2>Summary</h2><div class='summary'>")
    for group, title in (("testing", "Testing"), ("security", "Security testing"), ("deployment", "Deployment")):
        mine = [c for c in d["checks"] if assessments.CHECKS.get(c.get("key"), ("", ""))[1] == group]
        if mine:
            rows = "".join(f"<p><span>{e(c['label'])}</span><span class='tag o-{e(c['outcome'])}'>{_OUTCOME_TEXT[c['outcome']]}</span></p>" for c in mine)
            out.append(f"<div class='card'><h3>{title}</h3>{rows}</div>")
    out.append("</div>")

    out += ["<h2>Checks</h2><table><tr><th>Check</th><th>Result</th><th>Why</th><th>Tool</th><th>Time</th></tr>"]
    for c in d["checks"]:
        secs = f"{c['seconds']} s" if c["seconds"] is not None else ""
        out.append(
            f"<tr><td>{e(c['label'])}</td><td><span class='tag o-{e(c['outcome'])}'>{_OUTCOME_TEXT[c['outcome']]}</span></td>"
            f"<td>{e(c['why'])}</td><td>{e(c['tool'])}</td><td>{e(secs)}</td></tr>"
        )
    out.append("</table>")
    for c in d["checks"]:
        if not c["runId"]:
            continue
        counts_text = ", ".join(f"{n} {s}" for s, n in sorted(c["counts"].items()))
        rows = [("Target", c["target"]), ("Results", counts_text or "none"), *c["summary"]]
        out.append(f"<p><b>{e(c['label'])}</b> <span class='muted'>run {e(c['runId'])}</span></p><dl>")
        out += [f"<dt>{e(k)}</dt><dd>{e(v)}</dd>" for k, v in rows if v]
        out.append("</dl>")

    if d.get("qaMatrix"):
        qm = d["qaMatrix"]
        out.append("<h2>QA &amp; Code Review Summary</h2><div class='summary'>")
        out.append(
            f"<div class='card'><h3>Overall Test Results</h3>"
            f"<p><span>Total Test Cases</span><b>{qm['total']}</b></p>"
            f"<p><span>Passed</span><b>{len(qm['passedRows'])}</b></p>"
            f"<p><span>Failed</span><b>{len(qm['failedRows'])}</b></p>"
            f"<p><span>Not Run</span><b>{qm['notRun']}</b></p>"
            f"<p><span>Blocked</span><b>{qm['blocked']}</b></p>"
            f"<p><span>Pass Rate</span><b>{qm['passRate']:.1%}</b></p></div>"
        )
        out.append(
            f"<div class='card'><h3>Bug Priority Breakdown</h3>"
            f"<p><span>P1 – Critical/High</span><b>{qm['prioCounts']['P1']}</b></p>"
            f"<p><span>P2 – Major/Medium</span><b>{qm['prioCounts']['P2']}</b></p>"
            f"<p><span>P3 – Minor/Low</span><b>{qm['prioCounts']['P3']}</b></p></div>"
        )
        mod_rows = "".join(
            f"<p><span>{e(m)}</span><span>{c['Pass']}P / {c['Fail']}F / {c['Not Run']}NR / {c['Blocked']}B</span></p>"
            for m, c in qm["moduleCounts"].items()
        )
        if mod_rows:
            out.append(f"<div class='card'><h3>Results by Module</h3>{mod_rows}</div>")
        out.append("</div>")

        if qm["bugRows"]:
            out.append(f"<h2>Bug Register ({len(qm['bugRows'])})</h2><table><tr><th>Bug ID</th><th>TC ID</th><th>Priority</th><th>Module</th><th>Description</th><th>Notes</th></tr>")
            for b in qm["bugRows"][:MAX_DETAILED_FINDINGS]:
                out.append(f"<tr><td>{e(b[0])}</td><td>{e(b[1])}</td><td>{e(b[2])}</td><td>{e(b[3])}</td><td>{e(b[4])}</td><td>{e(b[5])}</td></tr>")
            out.append("</table>")

        if qm["rows"]:
            out.append(f"<h2>All Test Cases ({qm['total']})</h2><table><tr><th>TC ID</th><th>Scenario</th><th>Flow Step</th><th>Type</th><th>Priority</th><th>Status</th><th>Expected Result</th><th>Actual Result</th><th>Bug ID</th><th>Notes</th></tr>")
            for r in qm["rows"][:MAX_DETAILED_FINDINGS]:
                out.append(
                    f"<tr><td>{e(r[0])}</td><td>{e(r[1])}</td><td>{e(r[2])}</td><td>{e(r[3])}</td><td>{e(r[4])}</td>"
                    f"<td>{e(r[5])}</td><td>{e(r[6])}</td><td>{e(r[7])}</td><td>{e(r[8])}</td><td>{e(r[9])}</td></tr>"
                )
            out.append("</table>")
            if len(qm["rows"]) > MAX_DETAILED_FINDINGS:
                out.append(f"<p class='muted'>… {len(qm['rows']) - MAX_DETAILED_FINDINGS} more rows in the Excel (CSV) export.</p>")

    out.append(f"<h2>Findings ({len(d['findings'])})</h2>")
    if not d["findings"]:
        out.append("<p class='muted'>No failed results.</p>")
    for f in d["findings"][:MAX_DETAILED_FINDINGS]:
        out.append(f"<div class='finding'><p><span class='tag s-{e(f['severity'])}'>{e(f['severity'])}</span> <b>{e(f['name'])}</b>")
        out.append(f" <span class='muted'>{e(f['check'])}{' · ' + e(f['code']) if f['code'] else ''}{'' if f['blocking'] else ' · below fail level'}</span></p>")
        if f["description"]:
            out.append(f"<p>{e(f['description'])}</p>")
        if f["expected"] or f["actual"]:
            out.append(f"<dl><dt>Expected</dt><dd>{e(f['expected'])}</dd><dt>Actual</dt><dd>{e(f['actual'])}</dd></dl>")
        if f["reproduction"]:
            out.append(f"<pre>{e(f['reproduction'])}</pre>")
        out.append("</div>")
    if len(d["findings"]) > MAX_DETAILED_FINDINGS:
        out.append(f"<p class='muted'>… {len(d['findings']) - MAX_DETAILED_FINDINGS} more in the run pages.</p>")

    if d.get("explanations"):
        out.append(f"<h2>Problems &amp; AI Explanations ({len(d['explanations'])})</h2>")
        for ex in d["explanations"]:
            out.append(f"<div class='finding'><p><b>{e(ex['title'])}</b> <span class='muted'>{e(ex['subject'])} · {e(ex['model'])}</span></p>")
            if ex.get("cause"):
                out.append(f"<p>{e(ex['cause'])}</p>")
            if ex.get("evidence"):
                out.append(f"<pre>{e(ex['evidence'])}</pre>")
            if ex.get("fix"):
                out.append("<ul>" + "".join(f"<li>{e(fx)}</li>" for fx in ex["fix"]) + "</ul>")
            out.append("</div>")

    if d.get("screenshots"):
        out.append(f"<h2>Screenshots &amp; Visual Evidence ({len(d['screenshots'])})</h2><div class='shots'>")
        for sc in d["screenshots"]:
            out.append(f"<figure class='shot'><img src='{sc['dataUri']}' alt='{e(sc['label'])}'><figcaption><b>{e(sc['check'])}</b> · {e(sc['label'])}</figcaption></figure>")
        out.append("</div>")

    if d["gaps"]:
        out.append(f"<h2>Not covered ({len(d['gaps'])})</h2><table><tr><th>Check</th><th>Item</th><th>Status</th><th>Why</th></tr>")
        out += [f"<tr><td>{e(g['check'])}</td><td>{e(g['name'])}</td><td>{e(g['status'])}</td><td>{e(g['why'])}</td></tr>" for g in d["gaps"][:200]]
        out.append("</table>")

    out.append(f"<h2>Evidence ({len(d['evidence'])})</h2>")
    if d["evidence"]:
        out.append("<table><tr><th>Check</th><th>File</th><th>Size</th><th>SHA-256</th></tr>")
        out += [
            f"<tr><td>{e(f['check'])}</td><td>{e(f['label'])}<br><span class='muted'>{e(f['runId'])}/{e(f['name'])}</span></td>"
            f"<td>{e(f['bytes'])}</td><td class='hash'>{e(f['sha256'])}</td></tr>"
            for f in d["evidence"]
        ]
        out.append("</table>")
    else:
        out.append("<p class='muted'>No files stored.</p>")

    out.append(f"<h2>Policy</h2><p>Fail level: <b>{e(d['failAt'])}</b>.</p><ol>")
    out += [f"<li>{e(r)}</li>" for r in d["rules"]]
    out.append("</ol><footer>AgnoGuard · AI explanations and plans are advisory; they never change a result or the verdict. Secrets are removed from this report.</footer></body></html>")
    return "".join(out)


def finish_page(page: str, hidden: list[str]) -> str:
    """Last safety net on the finished HTML: exact secret values only (raw and escaped). Never the
    pattern redactor here; it works on plain text, not markup."""
    return product_settings.redact_known(page, [*hidden, *(html.escape(h) for h in hidden if html.escape(h) != h)])


# The PDF printer, run inside the browser container. The report HTML arrives on stdin; the
# page gets no network and no JavaScript.
_PDF_SCRIPT = r"""
import base64, sys
from playwright.sync_api import sync_playwright
page_html = sys.stdin.buffer.read().decode("utf-8")
with sync_playwright() as p:
    browser = p.chromium.launch(args=["--disable-dev-shm-usage"])
    context = browser.new_context(java_script_enabled=False, offline=True, accept_downloads=False, service_workers="block")
    context.route("**/*", lambda route: route.abort())
    page = context.new_page()
    page.set_content(page_html, wait_until="load", timeout=30000)
    pdf = page.pdf(format="A4", print_background=True, margin={"top": "14mm", "bottom": "14mm", "left": "12mm", "right": "12mm"})
    browser.close()
sys.stdout.write("@@AGPDF " + base64.b64encode(pdf).decode() + "\n")
"""


class PdfError(Exception):
    pass


def pdf_args(name: str) -> list[str]:
    """`docker run` for the PDF printer: same lockdown as the UI browser, plus no network at all."""
    from .sandbox import docker

    return [
        "run", "--rm", "--interactive",
        "--name", name,
        "--label", f"{docker.INSTANCE_LABEL}={docker.INSTANCE}",
        "--network", "none",
        "--memory", "1g", "--memory-swap", "1g",
        "--cpus", "1.0",
        "--pids-limit", "512",
        "--shm-size", "256m",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--user", "pwuser",
        docker.BROWSER_IMAGE, "python", "-c", _PDF_SCRIPT,
    ]  # fmt: skip


def render_pdf(page_html: str) -> bytes:
    from .sandbox import docker

    available, why = docker.status()
    if not available:
        raise PdfError(f"PDF needs Docker: {why}")
    if docker.run(["image", "inspect", docker.BROWSER_IMAGE], timeout=30).returncode != 0:
        with tempfile.TemporaryDirectory(prefix="agnoguard-browser-") as tmp:
            (Path(tmp) / "Dockerfile").write_text(docker.BROWSER_DOCKERFILE, encoding="utf-8")
            built = docker.run(docker.browser_build_args(Path(tmp)), timeout=settings.sandbox_build_timeout_s)
            if built.returncode != 0:
                raise PdfError("The browser image couldn't be downloaded.")
    name = f"agnoguard-pdf-{hashlib.sha256(page_html.encode()).hexdigest()[:12]}"
    try:
        out = subprocess.run(
            [docker._exe(), *pdf_args(name)], input=page_html.encode("utf-8"), capture_output=True,
            timeout=PDF_TIMEOUT_S, env=docker.env(),
        )  # fmt: skip
    except subprocess.TimeoutExpired as exc:
        docker.run(["rm", "--force", name])
        raise PdfError("Printing the PDF took too long.") from exc
    line = next((ln for ln in out.stdout.decode("utf-8", "replace").splitlines() if ln.startswith(PDF_PREFIX)), None)
    if out.returncode != 0 or line is None:
        log.warning("PDF printer failed: %s", redact(out.stderr.decode("utf-8", "replace")[-800:]))
        raise PdfError("The PDF couldn't be printed.")
    data = base64.b64decode(line[len(PDF_PREFIX):])
    if not data.startswith(b"%PDF-"):
        raise PdfError("The PDF printer returned something else.")
    return data


@handler("report.build")
def build(db: Session, job: Any) -> None:
    report = db.get(Report, job.payload["reportId"])
    if report is None or report.status not in ("queued", "building"):
        return
    assessment = db.get(Assessment, report.assessment_id)
    product = db.get(Product, report.product_id)
    if assessment is None or product is None:
        return
    report.status = "building"
    db.commit()
    try:
        data = collect(db, product, assessment)  # every text field already redacted
        page = finish_page(render_html(data, report.version, datetime.now(UTC)), _hidden(db, product.id))
        folder = report_dir(assessment.id)
        html_file = folder / f"report-v{report.version}.html"
        html_file.write_text(page, encoding="utf-8")
        files = [evidence.describe(html_file, "html", "Report (HTML)")]
        if settings.report_pdf:
            try:
                pdf_file = folder / f"report-v{report.version}.pdf"
                pdf_file.write_bytes(render_pdf(page))
                files.append(evidence.describe(pdf_file, "pdf", "Report (PDF)"))
            except PdfError as exc:
                report.pdf_error = str(exc)[:300]
        report.files = files
        report.verdict = data["verdict"]
        report.data = {k: data[k] for k in ("verdict", "reasons", "failAt", "findingCounts")} | {
            "checks": [{k: c[k] for k in ("key", "label", "outcome", "why", "runId", "blocking", "warnings")} for c in data["checks"]],
        }
        report.status, report.finished_at = "done", utcnow()
        # Only the newest report sets the assessment's verdict, and only if no run started meanwhile.
        newest = latest(db, assessment.id)
        if newest is not None and newest.id == report.id and report.fingerprint == fingerprint(db, product, assessment):
            assessment.verdict = data["verdict"]
        db.commit()
        audit.record(db, "system", "report.built", "assessment", assessment.id, {"reportId": report.id, "verdict": report.verdict, "version": report.version})
    except Exception:
        log.exception("Report %s failed", report.id)
        report.status, report.error, report.finished_at = "failed", "The report couldn't be built.", utcnow()
        db.commit()
        raise


_CSV_PREFIX = {"ui": "UI", "api": "API", "performance": "PERF", "security": "SEC", "deployment": "DEP"}
_CSV_TYPE = {"ui": "UI / Functional", "api": "API", "performance": "Performance", "security": "Security / Code Review", "deployment": "Deployment"}
_CSV_STEP = {"ui": "3. UI Flows", "api": "2. API Checks", "performance": "4. Load & Performance", "security": "1. Static & Code Review", "deployment": "5. Deployment Readiness"}
_CSV_STATUS = {"passed": "Pass", "failed": "Fail", "blocked": "Blocked", "error": "Blocked", "skipped": "Not Run", "unsupported": "Not Run", "inconclusive": "Inconclusive"}
_CSV_PRIORITY = {"critical": "P1", "high": "P1", "medium": "P2", "low": "P3", "info": "P3"}


def _csv_safe(val: str | None) -> str:
    text = (val or "").strip()
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _qa_matrix(db: Session, runs: dict[str, TestRun], hidden: list[str]) -> dict[str, Any]:
    run_ids = [r.id for r in runs.values() if r is not None]
    results = (
        db.scalars(select(TestResult).where(TestResult.run_id.in_(run_ids)).order_by(TestResult.capability, TestResult.executed_at)).all()
        if run_ids
        else []
    )
    counters: dict[str, int] = {}
    bug_num = 0
    rows: list[list[str]] = []
    passed_rows: list[list[str]] = []
    failed_rows: list[list[str]] = []
    bug_rows: list[list[str]] = []
    module_counts: dict[str, dict[str, int]] = {}
    prio_counts = {"P1": 0, "P2": 0, "P3": 0}

    for res in results:
        cap = res.capability or "test"
        counters[cap] = counters.get(cap, 0) + 1
        tc_id = f"{_CSV_PREFIX.get(cap, cap.upper()[:4])}-{counters[cap]:03d}"
        status_label = _CSV_STATUS.get(res.status, res.status.title())
        prio = _CSV_PRIORITY.get((res.severity or "").lower(), "P2" if status_label == "Fail" else "P3")
        bug_id = ""
        if status_label == "Fail":
            bug_num += 1
            bug_id = f"BUG-{bug_num:03d}"
            prio_counts[prio] = prio_counts.get(prio, 0) + 1
            bug_rows.append([bug_id, tc_id, prio, _CSV_TYPE.get(cap, cap), _csv_safe(clean(res.name, hidden)), _csv_safe(clean(res.reproduction or res.actual or res.description, hidden))])

        mod = module_counts.setdefault(_CSV_TYPE.get(cap, cap), {"Pass": 0, "Fail": 0, "Not Run": 0, "Blocked": 0})
        if status_label in mod:
            mod[status_label] += 1

        notes = " | ".join(p for p in [res.code, res.reproduction, res.error] if p)
        row = [
            tc_id,
            _csv_safe(clean(res.name, hidden)),
            _CSV_STEP.get(cap, cap.title()),
            _CSV_TYPE.get(cap, cap.title()),
            prio,
            status_label,
            _csv_safe(clean(res.expected or "Check passes without errors or findings", hidden)),
            _csv_safe(clean(res.actual or res.description or res.error or status_label, hidden)),
            bug_id,
            _csv_safe(clean(notes, hidden)),
        ]
        rows.append(row)
        if status_label == "Pass":
            passed_rows.append(row)
        elif status_label == "Fail":
            failed_rows.append(row)

    total = len(rows)
    not_run = sum(1 for r in rows if r[5] == "Not Run")
    blocked = sum(1 for r in rows if r[5] == "Blocked")
    pass_rate = round(len(passed_rows) / total, 3) if total else 0.0
    return {
        "rows": rows,
        "passedRows": passed_rows,
        "failedRows": failed_rows,
        "bugRows": bug_rows,
        "moduleCounts": module_counts,
        "prioCounts": prio_counts,
        "total": total,
        "notRun": not_run,
        "blocked": blocked,
        "passRate": pass_rate,
    }


def build_csv(db: Session, report: Report) -> str:
    """Export all test cases, passed/failed breakdowns, summary metrics, and a bug register as Excel-ready CSV."""
    assessment = db.get(Assessment, report.assessment_id)
    product = db.get(Product, report.product_id)
    product_name = _csv_safe(product.name if product else report.product_id)
    runs = _latest_runs(db, assessment) if assessment else {}
    qm = _qa_matrix(db, runs, _hidden(db, report.product_id))

    buf = io.StringIO()
    w = csv.writer(buf)
    header = ["TC ID", "Scenario", "Flow Step", "Type", "Priority", "Status", "Expected Result", "Actual Result", "Bug ID", "Notes"]

    w.writerow([f"{product_name} | All Test Cases"])
    w.writerow(header)
    w.writerows(qm["rows"])

    w.writerow([f"{product_name} | Passed ({len(qm['passedRows'])})"])
    w.writerow(header)
    w.writerows(qm["passedRows"])

    w.writerow([f"{product_name} | Failed ({len(qm['failedRows'])})"])
    w.writerow(header)
    w.writerows(qm["failedRows"])

    verdict_label = (report.verdict or "inconclusive").upper()

    w.writerow([f"{product_name} | QA & Code Review Summary"])
    w.writerow([f"Version: v{report.version} | Verdict: {verdict_label} | Generated: {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}"])
    w.writerow([])
    w.writerow(["Overall Test Results"])
    w.writerow(["Total Test Cases", qm["total"]])
    w.writerow(["Passed", len(qm["passedRows"])])
    w.writerow(["Failed", len(qm["failedRows"])])
    w.writerow(["Not Run", qm["notRun"]])
    w.writerow(["Blocked", qm["blocked"]])
    w.writerow(["Pass Rate", f"{qm['passRate']:.1%}"])
    w.writerow([])
    w.writerow(["Bug Priority Breakdown"])
    w.writerow(["P1 - Critical/High", qm["prioCounts"]["P1"]])
    w.writerow(["P2 - Major/Medium", qm["prioCounts"]["P2"]])
    w.writerow(["P3 - Minor/Low", qm["prioCounts"]["P3"]])
    w.writerow([])
    w.writerow(["Results by Module / Capability"])
    w.writerow(["Module", "Pass", "Fail", "Not Run", "Blocked"])
    for mod_name, counts in qm["moduleCounts"].items():
        w.writerow([mod_name, counts["Pass"], counts["Fail"], counts["Not Run"], counts["Blocked"]])
    w.writerow([])
    w.writerow(["Bug Register"])
    w.writerow(["Bug ID", "TC ID", "Priority", "Module", "Description", "Notes / Reproduction"])
    w.writerows(qm["bugRows"])

    return "\ufeff" + buf.getvalue()
