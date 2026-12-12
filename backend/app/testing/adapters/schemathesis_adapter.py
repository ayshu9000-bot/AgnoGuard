"""API testing with Schemathesis (pinned in pyproject.toml).

Schemathesis generates positive, negative and boundary test cases from the
OpenAPI spec and checks status codes, response schemas, error handling and
validation. We run its CLI with a fixed argument list, then normalise its JSON
and JUnit reports into AgnoGuard results.

Safety defaults:
- Only GET/HEAD/OPTIONS unless state-changing methods are explicitly approved.
- Rate limited, time boxed, one worker, per-request timeout.
- Production targets are refused (enforced before the run is created).
"""

import json
import random
import re
import xml.etree.ElementTree as ET
from importlib.metadata import version as pkg_version
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse, urlsplit

import httpx
import yaml
from pydantic import BaseModel, Field, field_validator

from .. import evidence
from ..redact import redact
from . import api_chain
from . import api_security_adapter
from .base import AdapterOutcome, ResultData, RunContext, run_process, same_origin_only, tool_env, venv_executable

TOOL = "schemathesis"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
SPEC_PROBES = ("/openapi.json", "/swagger.json", "/v3/api-docs", "/api/openapi.json", "/docs/openapi.json")
SEVERITY_ORDER = ["critical", "high", "medium", "low"]
SEVERITIES = set(SEVERITY_ORDER)


class ApiTestOptions(BaseModel):
    allow_state_changing: bool = Field(False, alias="allowStateChanging")
    max_examples: int = Field(25, ge=1, le=200, alias="maxExamples")
    max_seconds: int = Field(120, ge=10, le=900, alias="maxSeconds")
    rate_per_second: int = Field(20, ge=1, le=100, alias="ratePerSecond")
    request_timeout: float = Field(10, ge=1, le=60, alias="requestTimeout")
    exclude_paths: list[str] = Field(default_factory=list, max_length=20, alias="excludePaths")
    spec_path: str | None = Field(None, max_length=300, alias="specPath")
    spec_url: str | None = Field(None, max_length=500, alias="specUrl")
    seed: int | None = Field(None, ge=0, le=2**31)
    # Read-only: follow an id from a list to its item (API Action Agent). Never sends data.
    chain_calls: bool = Field(True, alias="chainCalls")
    # Contract-aware API security audit (BugTraceAI-API style, read-only GET checks).
    security_audit: bool = Field(True, alias="securityAudit")

    model_config = {"populate_by_name": True}

    @field_validator("exclude_paths")
    @classmethod
    def valid_regex(cls, values: list[str]) -> list[str]:
        for v in values:
            if len(v) > 200:
                raise ValueError("Exclusion pattern too long.")
            try:
                re.compile(v)
            except re.error as exc:
                raise ValueError(f"Invalid pattern: {v}") from exc
        return values


class SchemathesisAdapter:
    capability = "api"
    tool = TOOL

    def version(self) -> str:
        return pkg_version("schemathesis")

    # ── Spec resolution ──────────────────────────────────────────────────────
    def _resolve_spec(self, ctx: RunContext, opts: ApiTestOptions) -> tuple[str, bool, str] | None:
        """Returns (location, is_file, description) or None if no usable spec exists."""
        target = ctx.target_url
        repo_specs = [s["path"] for s in ctx.discovery.get("apiSpecs", [])]

        if opts.spec_path:
            if opts.spec_path not in repo_specs or ctx.product_root is None:
                raise ValueError("Unknown spec file.")
            return str(ctx.product_root / opts.spec_path), True, opts.spec_path
        if opts.spec_url:
            url = urljoin(target + "/", opts.spec_url.lstrip("/")) if opts.spec_url.startswith("/") else opts.spec_url
            if _origin(url) != _origin(target):
                raise ValueError("Spec URL must be on the target's host.")
            return url, False, url
        if runtime := ctx.discovery.get("runtimeApiSpec"):
            url = target + runtime
            if _looks_like_spec(url, opts.request_timeout, ctx.headers):
                return url, False, url
        if repo_specs and ctx.product_root is not None:
            return str(ctx.product_root / repo_specs[0]), True, repo_specs[0]
        for probe in SPEC_PROBES:
            url = target + probe
            if _looks_like_spec(url, opts.request_timeout, ctx.headers):
                return url, False, url
        return None

    def run(self, ctx: RunContext) -> AdapterOutcome:
        ver = self.version()
        outcome = lambda status, detail=None, **kw: AdapterOutcome(status=status, tool=TOOL, tool_version=ver, detail=detail, **kw)  # noqa: E731
        opts = ApiTestOptions.model_validate(ctx.options)

        if not _reachable(ctx.target_url, opts.request_timeout):
            return outcome("blocked", "Target unreachable", results=[ResultData("Target reachability", "blocked", description=f"No response from {ctx.target_url}")])

        try:
            spec = self._resolve_spec(ctx, opts)
        except ValueError as exc:
            return outcome("blocked", str(exc))
        if spec is None:
            return outcome(
                "blocked",
                "No API spec found",
                results=[ResultData("API schema", "unsupported", description="No OpenAPI spec found. Schema-based API testing is unavailable.")],
            )
        location, is_file, spec_label = spec

        seed = opts.seed if opts.seed is not None else random.randint(0, 2**31)
        out = ctx.work_dir
        # The tool follows a spec's references from this computer, so it only ever gets a checked local copy.
        try:
            location, base_url = checked_spec_copy(location, is_file, ctx, opts.request_timeout, out / "spec.json")
        except ValueError as exc:
            return outcome("blocked", str(exc), results=[ResultData("API schema", "blocked", description=str(exc))])
        is_file = True
        reports = {"json": out / "report.json", "junit": out / "junit.xml", "ndjson": out / "events.ndjson"}
        cmd = [
            venv_executable("schemathesis"), "run", location,
            "--checks", "all",
            "--max-examples", str(opts.max_examples),
            "--max-time", str(opts.max_seconds),
            "--workers", "1",
            "--request-timeout", str(opts.request_timeout),
            "--rate-limit", f"{opts.rate_per_second}/s",
            "--max-redirects", "0",
            "--report", "json,junit,ndjson",
            "--report-dir", str(out),
            "--report-json-path", str(reports["json"]),
            "--report-junit-path", str(reports["junit"]),
            "--report-ndjson-path", str(reports["ndjson"]),
            "--output-sanitize", "true",
            "--generation-database", "none",
            "--no-color",
            "--seed", str(seed),
        ]  # fmt: skip
        cmd += ["--url", base_url]
        for name, value in ctx.headers.items():  # test login (e.g. Authorization), from the product's settings
            cmd += ["--header", f"{name}: {value}"]
        if not opts.allow_state_changing:
            for method in SAFE_METHODS:
                cmd += ["--include-method", method]
        for pattern in opts.exclude_paths:
            cmd += ["--exclude-path-regex", pattern]

        log_path = out / "schemathesis.log"
        proc = run_process(cmd, cwd=out, log_path=log_path, timeout_s=opts.max_seconds + 120, should_cancel=ctx.should_cancel, env=tool_env())

        s = ctx.secrets + list(ctx.headers.values())
        artifacts = [a for a in (
            evidence.store_file(ctx.run_id, reports["json"], "schemathesis-report.json", "report", "Schemathesis JSON report", secrets=s),
            evidence.store_file(ctx.run_id, reports["junit"], "schemathesis-junit.xml", "report", "JUnit report", secrets=s),
            evidence.store_file(ctx.run_id, reports["ndjson"], "schemathesis-events.ndjson", "events", "Request/response events", secrets=s),
            evidence.store_file(ctx.run_id, log_path, "schemathesis.log", "log", "Tool output", secrets=s),
        ) if a]  # fmt: skip
        reproduce = {"seed": seed, "spec": spec_label, "methods": "all" if opts.allow_state_changing else ",".join(SAFE_METHODS)}

        if proc.cancelled:
            return outcome("cancelled", "Cancelled", artifacts=artifacts, summary=reproduce)
        if proc.timed_out:
            return outcome("error", "Tool timed out", artifacts=artifacts, summary=reproduce)
        if proc.out_of_memory:
            return outcome("error", "Tool stopped: it used too much memory", artifacts=artifacts, summary=reproduce)
        if not reports["json"].exists() or proc.exit_code not in (0, 1):
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-1500:] if log_path.exists() else ""
            detail = "Couldn't load the API spec" if "schema" in tail.lower() and "load" in tail.lower() else "Schemathesis failed"
            return outcome("error", detail, artifacts=artifacts, summary=reproduce, results=[ResultData("Schemathesis run", "error", error=redact(tail))])

        results, summary = parse_reports(reports["json"], reports["junit"])
        spec_doc = api_chain.load_spec(location, is_file, opts.request_timeout, ctx.headers) if (opts.chain_calls or opts.security_audit) else None
        if opts.chain_calls and spec_doc:
            chains = api_chain.find_chains(spec_doc)
            if chains:
                with httpx.Client(headers=ctx.headers, timeout=min(opts.request_timeout, 10), follow_redirects=False, event_hooks=same_origin_only(ctx.target_url)) as client:
                    linked = api_chain.run_chains(client, ctx.target_url.rstrip("/"), chains)
                results += linked
                summary["chainsTotal"] = len(linked)
                summary["chainsFailed"] = sum(r.status == "failed" for r in linked)
        if opts.security_audit:
            sec_results, sec_art = api_security_adapter.run_api_security(ctx, ctx.target_url.rstrip("/"), spec_doc, timeout_s=min(opts.request_timeout, 10))
            results += sec_results
            if sec_art:
                artifacts.append(sec_art)
        for key, status in (("passed", "passed"), ("failed", "failed"), ("errors", "error")):
            summary[key] = sum(r.status == status for r in results)
        summary.update(reproduce)
        return outcome("completed", None, results=results, summary=summary, artifacts=artifacts)


# ── Report parsing ───────────────────────────────────────────────────────────
def parse_reports(json_path: Path, junit_path: Path) -> tuple[list[ResultData], dict[str, Any]]:
    report = json.loads(json_path.read_text(encoding="utf-8"))
    titles: dict[str, str] = {}
    severity: dict[tuple[str, str], str] = {}
    for f in report.get("failures", []):
        titles[f["code"]] = f.get("title", f["code"])
        for op in f.get("operations", []):
            sev = str(f.get("severity", "medium")).lower()
            severity[(f["code"], op)] = sev if sev in SEVERITIES else "medium"

    results: list[ResultData] = []
    if junit_path.exists():
        raw = junit_path.read_text(encoding="utf-8", errors="replace")
        if "<!DOCTYPE" in raw or "<!ENTITY" in raw:
            raise ValueError("Unexpected JUnit content")
        for tc in ET.fromstring(raw).iter("testcase"):
            name = tc.get("name", "unknown")
            duration = int(float(tc.get("time", "0")) * 1000)
            failures, errors, skipped = tc.findall("failure"), tc.findall("error"), tc.find("skipped")
            for f in failures:
                # One <failure> can report several checks, e.g. message="ST101, ST103".
                codes = [c.strip() for c in f.get("message", "").split(",") if c.strip()]
                parsed = _parse_failure_text(f.text or "")
                sevs = [severity.get((c, name), "medium") for c in codes] or ["medium"]
                results.append(
                    ResultData(
                        name=f"{name} · {' + '.join(titles.get(c, c) for c in codes)}",
                        status="failed",
                        severity=min(sevs, key=SEVERITY_ORDER.index),
                        code=", ".join(codes),
                        description=redact(parsed["description"]),
                        expected=redact(parsed["expected"]),
                        actual=redact(parsed["actual"]),
                        reproduction=redact(parsed["reproduction"]),
                        evidence=["schemathesis-junit.xml", "schemathesis-events.ndjson"],
                        duration_ms=duration,
                    )
                )
            for e in errors:
                results.append(ResultData(name=name, status="error", error=redact(e.text or e.get("message", "")), duration_ms=duration))
            if skipped is not None:
                results.append(ResultData(name=name, status="skipped", description=skipped.get("message"), duration_ms=duration))
            if not failures and not errors and skipped is None:
                results.append(ResultData(name=name, status="passed", description="All checks passed", duration_ms=duration))

    for err in report.get("errors", []):
        label = err.get("label") or err.get("operation") or "API operation"
        results.append(ResultData(name=str(label), status="error", error=redact(json.dumps(err)[:2000])))

    ops = report.get("operations", {})
    cases = report.get("test_cases", {})
    summary = {
        "operationsTotal": ops.get("selected", 0),
        "operationsTested": ops.get("tested", 0),
        "operationsSkipped": ops.get("skipped", 0),
        "testCasesGenerated": cases.get("generated", 0),
        "uniqueFailures": cases.get("unique_failures", 0),
        "passed": sum(r.status == "passed" for r in results),
        "failed": sum(r.status == "failed" for r in results),
        "errors": sum(r.status == "error" for r in results),
        "complete": bool(report.get("complete")),
        "stopReason": report.get("stop_reason"),
        "phases": {k: v.get("status") for k, v in report.get("phases", {}).items()},
    }
    return results, summary


def _parse_failure_text(text: str) -> dict[str, str | None]:
    lines = text.splitlines()
    title_idx = next((i for i, l in enumerate(lines) if re.match(r"^- ST\d+", l.strip())), None)
    resp_idx = next((i for i, l in enumerate(lines) if re.match(r"^\[\d{3}\]", l.strip())), None)
    repro_idx = next((i for i, l in enumerate(lines) if l.strip().startswith("Reproduce with")), None)

    description = None
    if title_idx is not None:
        end = resp_idx if resp_idx is not None else len(lines)
        body = [l.strip() for l in lines[title_idx:end] if l.strip()]
        # Keep check titles ("- ST101 Server error" → "Server error") and their details.
        cleaned = [re.sub(r"^- ST\d+\s+", "", l) for l in body if not l.startswith(("Expected:", "Documented:"))]
        # With a single check, the first line just repeats the result name.
        if sum(1 for l in body if re.match(r"^- ST\d+", l)) == 1:
            cleaned = cleaned[1:]
        description = "\n".join(cleaned) or None

    expected = next((l.strip() for l in lines if l.strip().startswith(("Expected:", "Documented:"))), None)

    actual = None
    if resp_idx is not None:
        status_line = lines[resp_idx].strip().rstrip(":")
        body = next((l.strip().strip("`") for l in lines[resp_idx + 1 : (repro_idx or len(lines))] if l.strip()), "")
        actual = f"{status_line} {body}".strip()

    reproduction = None
    if repro_idx is not None:
        reproduction = next((l.strip() for l in lines[repro_idx + 1 :] if l.strip().startswith("curl")), None)
    return {"description": description, "expected": expected, "actual": actual, "reproduction": reproduction}


def _origin(url: str) -> tuple[str, str, int | None]:
    p = urlparse(url)
    return (p.scheme, (p.hostname or "").lower(), p.port)


def _reachable(url: str, timeout: float) -> bool:
    try:
        httpx.get(url, timeout=min(timeout, 10), follow_redirects=False)
        return True
    except httpx.HTTPError:
        return False


_KNOWN_DIALECTS = ("https://json-schema.org/", "http://json-schema.org/", "https://spec.openapis.org/")
MAX_SPEC_NODES = 500_000  # also stops YAML aliases that expand without end


def external_reference(doc: Any) -> str | None:
    """The first thing in the spec that would make the tool read another file or address, or None."""
    stack, seen = [doc], 0
    while stack:
        node = stack.pop()
        seen += 1
        if seen > MAX_SPEC_NODES:
            return "too many entries to check"
        if isinstance(node, dict):
            for key, value in node.items():
                # "$id" changes what a local "#/..." reference points at, so it is refused as well.
                # operationRef (on response links) is fetched like a $ref
                if key in ("$ref", "$dynamicRef", "$recursiveRef", "operationRef") and isinstance(value, str) and not value.startswith("#"):
                    return f"{key}: {value[:120]}"
                if key in ("$id", "externalValue") and isinstance(value, str):
                    return f"{key}: {value[:120]}"
                # The tool downloads an unfamiliar dialect; only the published ones are let through.
                if key in ("$schema", "jsonSchemaDialect") and isinstance(value, str) and not value.startswith(_KNOWN_DIALECTS):
                    return f"{key}: {value[:120]}"
                stack.append(value)
        elif isinstance(node, list):
            stack.extend(node)
    return None


def checked_spec_copy(location: str, is_file: bool, ctx: RunContext, timeout: float, destination: Path) -> tuple[str, str]:
    """Read the spec ourselves, refuse outside references and save a copy. Returns (path, base URL)."""
    try:
        if is_file:
            path = Path(location).resolve()
            if ctx.product_root is None or ctx.product_root.resolve() not in path.parents or path.stat().st_size > api_chain.MAX_SPEC_BYTES:
                raise ValueError("The API spec file is outside the product or too large.")
            raw = path.read_bytes()
        else:
            with httpx.Client(headers=ctx.headers, timeout=min(timeout, 10), follow_redirects=False, event_hooks=same_origin_only(ctx.target_url)) as client:
                response = client.get(location)
            if response.status_code != 200 or len(response.content) > api_chain.MAX_SPEC_BYTES:
                raise ValueError("The API spec could not be read from the target.")
            raw = response.content
        doc = yaml.safe_load(raw.decode("utf-8-sig", errors="replace"))  # JSON is valid YAML
    except (OSError, httpx.HTTPError, yaml.YAMLError, RecursionError) as exc:
        raise ValueError("Couldn't load the API spec") from exc
    if not isinstance(doc, dict):
        raise ValueError("Couldn't load the API spec")
    if found := external_reference(doc):
        raise ValueError(f"The API spec refers outside itself ({found}). Bundle it into one file to test it.")
    destination.write_text(json.dumps(doc, default=str), encoding="utf-8")

    base = ctx.target_url
    if not is_file:  # a spec served by the app may name a path prefix; the host is always the target's
        servers = doc.get("servers")
        declared = doc.get("basePath") or (servers[0].get("url") if isinstance(servers, list) and servers and isinstance(servers[0], dict) else "")
        prefix = urlsplit(str(declared or "")).path.rstrip("/")
        if prefix.startswith("/") and "{" not in prefix:
            base = ctx.target_url.rstrip("/") + prefix
    return str(destination), base


def _looks_like_spec(url: str, timeout: float, headers: dict[str, str] | None = None) -> bool:
    try:
        r = httpx.get(url, headers=headers or {}, timeout=min(timeout, 10), follow_redirects=False)
        if r.status_code != 200 or len(r.content) > 20 * 1024 * 1024:
            return False
        doc = r.json()
        return isinstance(doc, dict) and ("openapi" in doc or "swagger" in doc)
    except (httpx.HTTPError, ValueError):
        return False
