"""Performance testing with Locust (pinned in pyproject.toml).

We run Locust headless with AgnoGuard's own locustfile (locustfile_template.py) against the
sandbox or an authorised non-production URL, then turn its CSV stats into results.

Safety:
- GET requests only. No form posts, no state changes.
- Hard caps on users, ramp-up, duration and request rate (see PerformanceOptions).
- Anything above the "normal load" line needs explicit approval.
- Locust stops itself at the time limit; we also kill it at limit + 60 s.
- The test stops early when more than half of the requests fail (safety stop).
- Production targets are refused before a run is created.
"""

import csv
import json
import shutil
from importlib.metadata import version as pkg_version
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from .. import evidence
from ..redact import redact
from .base import AdapterOutcome, ResultData, RunContext, run_process, tool_env, venv_executable

TOOL = "locust"
TEMPLATE = Path(__file__).with_name("locustfile_template.py")
SPEC_PROBES = ("/openapi.json", "/swagger.json", "/v3/api-docs", "/api/openapi.json")
MAX_ENDPOINTS = 20

# Normal load: runs without approval. Above this, approval is required. Hard caps can't be exceeded.
NORMAL = {"users": 20, "seconds": 120, "rps": 25}
MAX_TOTAL_RPS = 100


class PerformanceOptions(BaseModel):
    users: int = Field(10, ge=1, le=50)
    spawn_rate: float = Field(2, ge=0.5, le=10, alias="spawnRate")
    duration_seconds: int = Field(60, ge=15, le=300, alias="durationSeconds")
    rate_per_user: float = Field(1.0, ge=0.1, le=5, alias="ratePerUser")
    paths: list[str] = Field(default_factory=list, max_length=MAX_ENDPOINTS)
    p95_ms: int = Field(1000, ge=50, le=30_000, alias="p95Ms")
    max_error_rate: float = Field(1.0, ge=0, le=50, alias="maxErrorRate", description="percent")
    request_timeout: float = Field(10, ge=1, le=60, alias="requestTimeout")

    model_config = {"populate_by_name": True}

    @field_validator("paths")
    @classmethod
    def valid_paths(cls, values: list[str]) -> list[str]:
        out = []
        for v in values:
            v = v.strip()
            if not v.startswith("/") or "//" in v or len(v) > 300 or any(c.isspace() for c in v):
                raise ValueError(f"Use paths like /items, not full URLs: {v[:60]}")
            out.append(v)
        return out

    @model_validator(mode="after")
    def total_rate_cap(self) -> "PerformanceOptions":
        if self.total_rps > MAX_TOTAL_RPS:
            raise ValueError(f"Too much load: at most {MAX_TOTAL_RPS} requests per second in total.")
        return self

    @property
    def total_rps(self) -> float:
        return round(self.users * self.rate_per_user, 2)

    def needs_approval(self) -> bool:
        return self.users > NORMAL["users"] or self.duration_seconds > NORMAL["seconds"] or self.total_rps > NORMAL["rps"]


class LocustAdapter:
    capability = "performance"
    tool = TOOL

    def version(self) -> str:
        return pkg_version("locust")

    def run(self, ctx: RunContext) -> AdapterOutcome:
        ver = self.version()
        outcome = lambda status, detail=None, **kw: AdapterOutcome(status=status, tool=TOOL, tool_version=ver, detail=detail, **kw)  # noqa: E731
        opts = PerformanceOptions.model_validate(ctx.options)

        if not _reachable(ctx.target_url, opts.request_timeout):
            return outcome("blocked", "Target unreachable", results=[ResultData("Target reachability", "blocked", description=f"No response from {ctx.target_url}")])

        endpoints, source = choose_endpoints(ctx, opts)
        out = ctx.work_dir
        config = {
            "endpoints": endpoints,
            "ratePerUser": opts.rate_per_user,
            "abortErrorRate": 0.5,
            "timeout": opts.request_timeout,
            "abortFile": str(out / "aborted.json"),
        }
        # Evidence copy without header values; the tool's copy (with them) is deleted with the work folder.
        evidence_config = out / "config-public.json"
        evidence_config.write_text(json.dumps({**config, "headers": sorted(ctx.headers)}, indent=2), encoding="utf-8")
        config_path = out / "config.json"
        config_path.write_text(json.dumps({**config, "headers": ctx.headers}, indent=2), encoding="utf-8")
        locustfile = out / "agnoguard_locustfile.py"
        shutil.copyfile(TEMPLATE, locustfile)

        prefix = out / "locust"
        log_path = out / "locust.log"
        cmd = [
            venv_executable("locust"),
            "-f", str(locustfile),
            "--headless",
            "--users", str(opts.users),
            "--spawn-rate", str(opts.spawn_rate),
            "--run-time", f"{opts.duration_seconds}s",
            "--host", ctx.target_url,
            "--csv", str(prefix),
            "--only-summary",
            "--stop-timeout", "5",
            "--exit-code-on-error", "0",
            "--loglevel", "WARNING",
            "--logfile", str(log_path),
        ]  # fmt: skip
        proc = run_process(
            cmd, cwd=out, log_path=out / "locust-console.log", timeout_s=opts.duration_seconds + 60,
            should_cancel=ctx.should_cancel, env=tool_env({"AGNOGUARD_LOCUST_CONFIG": str(config_path)}),
        )  # fmt: skip

        stats_csv, failures_csv = Path(f"{prefix}_stats.csv"), Path(f"{prefix}_failures.csv")
        s = ctx.secrets + list(ctx.headers.values())
        artifacts = [a for a in (
            evidence.store_file(ctx.run_id, stats_csv, "locust-stats.csv", "report", "Response times per endpoint", secrets=s),
            evidence.store_file(ctx.run_id, failures_csv, "locust-failures.csv", "report", "Failures", secrets=s),
            evidence.store_file(ctx.run_id, Path(f"{prefix}_stats_history.csv"), "locust-history.csv", "report", "Stats over time", secrets=s),
            evidence.store_file(ctx.run_id, evidence_config, "locust-config.json", "config", "Load settings", secrets=s),
            evidence.store_file(ctx.run_id, out / "locust-console.log", "locust.log", "log", "Tool output", secrets=s),
        ) if a]  # fmt: skip
        load = {
            "users": opts.users, "spawnRate": opts.spawn_rate, "durationSeconds": opts.duration_seconds,
            "maxRps": opts.total_rps, "endpoints": len(endpoints), "endpointSource": source,
        }  # fmt: skip

        if proc.cancelled:
            return outcome("cancelled", "Cancelled", artifacts=artifacts, summary=load)
        if proc.timed_out:
            return outcome("error", "Tool didn't stop in time", artifacts=artifacts, summary=load)
        if proc.out_of_memory:  # its statistics file is only partly written: nothing from it is a result
            return outcome("error", "Tool stopped: it used too much memory", artifacts=artifacts, summary=load)
        if not stats_csv.exists():
            tail = (out / "locust-console.log").read_text(encoding="utf-8", errors="replace")[-1500:] if (out / "locust-console.log").exists() else ""
            return outcome("error", "Locust failed", artifacts=artifacts, summary=load, results=[ResultData("Locust run", "error", error=redact(tail))])

        aborted = json.loads((out / "aborted.json").read_text(encoding="utf-8")) if (out / "aborted.json").exists() else None
        results, summary, metrics = parse_stats(stats_csv, failures_csv, opts, aborted)
        summary.update(load)
        if summary["requests"] == 0:
            return outcome("error", "No requests completed", artifacts=artifacts, summary=summary, metrics=metrics,
                           results=[ResultData("Load test", "error", error="Locust sent no requests. Nothing was measured.")])  # fmt: skip
        return outcome("completed", "Stopped early: too many errors" if aborted else None, results=results, summary=summary, metrics=metrics, artifacts=artifacts)


# ── Endpoints ────────────────────────────────────────────────────────────────
def choose_endpoints(ctx: RunContext, opts: PerformanceOptions) -> tuple[list[dict[str, Any]], str]:
    """User paths, else GET operations from the API spec, else the home page."""
    if opts.paths:
        return [{"path": p, "weight": 1} for p in opts.paths], "chosen"
    spec = _load_spec(ctx, opts.request_timeout)
    if spec:
        paths = spec_get_paths(spec)
        if paths:
            return [{"path": p, "weight": 1} for p in paths[:MAX_ENDPOINTS]], "api spec"
    return [{"path": "/", "weight": 1}], "home page"


def spec_get_paths(spec: dict[str, Any]) -> list[str]:
    """GET paths from an OpenAPI/Swagger document. Path parameters get the sample value 1."""
    base = ""
    if isinstance(spec.get("basePath"), str):  # Swagger 2
        base = spec["basePath"].rstrip("/")
        # Locust requests a full URL as it is, so a base naming a host would send the test headers there.
        if not base.startswith("/"):
            base = ""
    elif isinstance(spec.get("servers"), list) and spec["servers"]:
        first = spec["servers"][0]
        url = str(first.get("url", "")) if isinstance(first, dict) else ""
        base = urlparse(url).path.rstrip("/") if url.startswith(("http://", "https://", "/")) else ""
    plain, templated = [], []
    for path, ops in (spec.get("paths") or {}).items():
        if not isinstance(ops, dict) or "get" not in ops or not isinstance(path, str) or not path.startswith("/"):
            continue
        if "{" in path:
            import re

            templated.append(base + re.sub(r"\{[^}/]+\}", "1", path))
        else:
            plain.append(base + path)
    return plain + templated  # list endpoints first: they exist without sample data


def _load_spec(ctx: RunContext, timeout: float) -> dict[str, Any] | None:
    runtime = ctx.discovery.get("runtimeApiSpec")
    probes = ([runtime] if runtime else []) + [p for p in SPEC_PROBES if p != runtime]
    for probe in probes:
        try:
            r = httpx.get(ctx.target_url + probe, headers=ctx.headers, timeout=min(timeout, 10), follow_redirects=False)
            if r.status_code == 200 and len(r.content) < 20 * 1024 * 1024:
                doc = r.json()
                if isinstance(doc, dict) and ("openapi" in doc or "swagger" in doc):
                    return doc
        except (httpx.HTTPError, ValueError):
            continue
    for spec in ctx.discovery.get("apiSpecs", []):
        if ctx.product_root is None:
            break
        path = (ctx.product_root / spec["path"]).resolve()
        if ctx.product_root.resolve() not in path.parents or not path.is_file() or path.stat().st_size > 5 * 1024 * 1024:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            doc = json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)
        except (ValueError, yaml.YAMLError):
            continue
        if isinstance(doc, dict):
            return doc
    return None


# ── Stats ────────────────────────────────────────────────────────────────────
def _num(row: dict[str, str], key: str) -> float:
    try:
        return float(row.get(key) or 0)
    except ValueError:
        return 0.0


def parse_stats(stats_csv: Path, failures_csv: Path, opts: PerformanceOptions, aborted: dict | None) -> tuple[list[ResultData], dict[str, Any], dict[str, Any]]:
    with open(stats_csv, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    endpoints = [r for r in rows if r.get("Name") != "Aggregated"]
    agg = next((r for r in rows if r.get("Name") == "Aggregated"), None) or {}

    def summary_of(r: dict[str, str]) -> dict[str, Any]:
        requests, failures = int(_num(r, "Request Count")), int(_num(r, "Failure Count"))
        return {
            "name": f"{r.get('Type') or 'GET'} {r.get('Name')}",
            "requests": requests,
            "failures": failures,
            "errorRate": round(100 * failures / requests, 2) if requests else 0.0,
            "rps": round(_num(r, "Requests/s"), 2),
            "avgMs": round(_num(r, "Average Response Time")),
            "p50Ms": round(_num(r, "50%")),
            "p95Ms": round(_num(r, "95%")),
            "p99Ms": round(_num(r, "99%")),
            "maxMs": round(_num(r, "Max Response Time")),
        }

    total = summary_of(agg)
    per_endpoint = [summary_of(r) for r in endpoints]
    results: list[ResultData] = []

    p95_ok = total["p95Ms"] <= opts.p95_ms
    results.append(ResultData(
        name="Response time (p95)", status="passed" if p95_ok else "failed", severity=None if p95_ok else "medium", code="PERF-P95",
        description=f"95% of requests finished within {total['p95Ms']} ms.",
        expected=f"≤ {opts.p95_ms} ms", actual=f"{total['p95Ms']} ms (p50 {total['p50Ms']} ms, p99 {total['p99Ms']} ms, max {total['maxMs']} ms)",
    ))  # fmt: skip
    err_ok = total["errorRate"] <= opts.max_error_rate
    results.append(ResultData(
        name="Error rate", status="passed" if err_ok else "failed", severity=None if err_ok else "high", code="PERF-ERR",
        description=f"{total['failures']} of {total['requests']} requests failed (server errors, timeouts, connection errors).",
        expected=f"≤ {opts.max_error_rate}%", actual=f"{total['errorRate']}%",
    ))  # fmt: skip
    if aborted:
        results.append(ResultData(
            name="Safety stop", status="failed", severity="high", code="PERF-ABORT",
            description="The test stopped early because more than half of the requests failed. The app may be overloaded or down.",
            actual=f"{round(100 * aborted.get('failRatio', 0), 1)}% failed after {aborted.get('requests', 0)} requests",
        ))  # fmt: skip

    for e in per_endpoint:
        slow, failing = e["p95Ms"] > opts.p95_ms, e["errorRate"] > opts.max_error_rate
        results.append(ResultData(
            name=e["name"], status="failed" if slow or failing else "passed",
            severity=("high" if failing else "medium") if slow or failing else None,
            description=f"{e['requests']} requests · {e['rps']} req/s · p95 {e['p95Ms']} ms · {e['failures']} failed",
            expected=f"p95 ≤ {opts.p95_ms} ms, errors ≤ {opts.max_error_rate}%",
            actual=f"p95 {e['p95Ms']} ms, errors {e['errorRate']}%",
        ))  # fmt: skip

    if failures_csv.exists():
        with open(failures_csv, encoding="utf-8", newline="") as fh:
            for f in csv.DictReader(fh):
                results.append(ResultData(
                    name=f"{f.get('Method', 'GET')} {f.get('Name')} · {redact(f.get('Error', ''), limit=200)}",
                    status="failed", severity="high", code="PERF-FAIL",
                    description=f"Happened {f.get('Occurrences', '?')} times.", actual=redact(f.get("Error", "")),
                ))  # fmt: skip

    summary = {
        "requests": total["requests"],
        "rps": total["rps"],
        "p95Ms": total["p95Ms"],
        "errorRate": total["errorRate"],
        "passed": sum(r.status == "passed" for r in results),
        "failed": sum(r.status == "failed" for r in results),
        "errors": 0,
        "aborted": bool(aborted),
    }
    metrics = {"total": total, "endpoints": per_endpoint, "thresholds": {"p95Ms": opts.p95_ms, "maxErrorRate": opts.max_error_rate}}
    return results, summary, metrics


def _reachable(url: str, timeout: float) -> bool:
    try:
        httpx.get(url, timeout=min(timeout, 10), follow_redirects=False)
        return True
    except httpx.HTTPError:
        return False
