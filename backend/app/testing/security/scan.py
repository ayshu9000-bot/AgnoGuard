"""Security checks: Semgrep (code), Gitleaks (secrets), OSV-Scanner and Trivy (dependencies,
configuration), and optionally ZAP baseline (the running app, passive only).

Every scanner runs in its own throwaway container (see docker.scanner_args): the product's source is
copied in, never mounted, and only the scanner's own JSON report is copied out. The product's code is
never executed, only read. Nothing here runs on the host.

A scanner that finds nothing is "passed" (no problem found in what it looked at, not a proof). A
scanner that could not run is "error" or "blocked", never "passed".
"""

import json
import logging
import os
import subprocess
import tarfile
import tempfile
import time
from types import SimpleNamespace
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from ...config import settings
from ...sandbox import docker
from .. import evidence
from ..redact import redact
from ..mobile import security as mobile_security
from . import pentest
from ..security import parsers as P
from ..base import AdapterOutcome, ResultData, RunContext, run_process
from ..web.ui_check import browser_url

EGRESS_SCRIPT = Path(__file__).parents[2] / "sandbox" / "egress_proxy.py"
TOOL = "security"
TOOL_VERSION = "bundle-1"  # the scanner versions are in docker.SCANNER_IMAGES and in the run summary
_log = logging.getLogger("agnoguard.security")
_SCANNER_MEMORY = {"gitleaks": "512m", "osv-scanner": "1g", "semgrep": "1536m", "trivy": "1536m", "zap": "2560m"}


class SecurityOptions(BaseModel):
    code: bool = True  # Semgrep
    secrets: bool = True  # Gitleaks
    dependencies: bool = True  # OSV-Scanner + Trivy
    config: bool = True  # Trivy (Dockerfiles, Kubernetes, Terraform)
    web: bool = False  # ZAP baseline against the running app
    pentest: bool = False  # BugTraceAI 6-phase dynamic pentest
    pentest_mode: Literal["safe", "audit"] = Field("safe", alias="pentestMode")
    web_minutes: int = Field(1, ge=1, le=5, alias="webMinutes")
    max_seconds: int = Field(default_factory=lambda: settings.security_max_seconds, ge=120, le=7200, alias="maxSeconds")
    max_findings: int = Field(100, ge=10, le=500, alias="maxFindings")

    model_config = {"populate_by_name": True}

    def needs_approval(self) -> bool:
        return bool(self.pentest and self.pentest_mode == "audit")


@dataclass
class Scan:
    key: str  # semgrep | gitleaks | osv-scanner | trivy | zap
    label: str
    command: list[str]
    report: str  # path inside the container
    parse: Callable[[str], list[P.Finding] | None]
    network: str | None = "default"  # "default" = internet, "none" = no network
    volumes: dict[str, str] = field(default_factory=dict)
    ok_codes: tuple[int, ...] = (0, 1)
    scrub: Callable[[str], str] | None = None  # removes source lines and response text before the report is stored


def scans(opts: SecurityOptions) -> list[Scan]:
    plan: list[Scan] = []
    if opts.secrets:
        plan.append(Scan("gitleaks", "Secrets", ["dir", "/src", "--report-format", "json", "--report-path", "/tmp/report.json", "--redact", "--exit-code", "0", "--no-banner"], "/tmp/report.json", P.parse_gitleaks, network="none"))  # noqa: E501
    if opts.code:
        plan.append(Scan("semgrep", "Code", ["semgrep", "scan", "--config", "p/default", "--json", "--output", "/tmp/report.json", "--metrics", "off", "--quiet", "--timeout", "30", "--max-target-bytes", "1000000", *[a for p in settings.security_code_exclude for a in ("--exclude", p)], "/src"], "/tmp/report.json", P.parse_semgrep, scrub=P.scrub_semgrep))  # noqa: E501
    if opts.dependencies:
        plan.append(Scan("osv-scanner", "Dependencies", ["scan", "--format", "json", "--output", "/tmp/report.json", "-r", "/src"], "/tmp/report.json", P.parse_osv, ok_codes=(0, 1, 128)))
    kinds = [k for k, on in (("vuln", opts.dependencies), ("misconfig", opts.config)) if on]
    if kinds:
        plan.append(Scan("trivy", "Configuration" if kinds == ["misconfig"] else "Dependencies and configuration", ["fs", "--scanners", ",".join(kinds), "--format", "json", "--output", "/tmp/report.json", "--cache-dir", "/cache", "--quiet", "--exit-code", "0", "/src"], "/tmp/report.json", P.parse_trivy, scrub=P.scrub_trivy, volumes={docker.TRIVY_CACHE_VOLUME: "/cache"}))  # noqa: E501
    return plan


@dataclass
class ScanRun:
    scan: Scan
    status: str  # ok | skipped | error | blocked | cancelled
    findings: list[P.Finding] = field(default_factory=list)
    detail: str = ""
    seconds: float = 0.0
    report: Path | None = None
    log: Path | None = None


class SecurityAdapter:
    capability = "security"
    tool = TOOL

    def version(self) -> str:
        return TOOL_VERSION

    def run(self, ctx: RunContext) -> AdapterOutcome:
        outcome = lambda status, detail=None, **kw: AdapterOutcome(status=status, tool=TOOL, tool_version=TOOL_VERSION, detail=detail, **kw)  # noqa: E731
        opts = SecurityOptions.model_validate(ctx.options)

        if ctx.product_root is None or not ctx.product_root.is_dir():
            return outcome("blocked", "No source", results=[ResultData("Source", "blocked", description="There is no source code to scan.")])

        is_mobile = ctx.discovery.get("applicationType") in ("mobile-app", "mobile-artifact")
        mobile_results: list[ResultData] = []
        mobile_art: dict[str, Any] | None = None
        if is_mobile:
            ctx.progress("Mobile manifest & security audit")
            mobile_results, mobile_art = mobile_security.scan_mobile(ctx)

        pentest_results: list[ResultData] = []
        pentest_art: dict[str, Any] | None = None
        if opts.pentest and ctx.target_url.startswith(("http://", "https://")):
            pentest_results, pentest_art = pentest.run_pentest(ctx, ctx.target_url, mode=opts.pentest_mode)

        available, why = docker.status()
        if not available:
            if is_mobile and mobile_results:
                arts = [mobile_art] if mobile_art else []
                return outcome("completed", "Docker scanners skipped: " + why, artifacts=arts, results=mobile_results)
            return outcome("blocked", why, results=[ResultData("Scanners", "blocked", description="Security scanners run in Docker. " + why)])

        plan = scans(opts)
        web = _web_scan(ctx, opts) if opts.web else None
        if web:
            plan.append(web)
        if not plan:
            return outcome("blocked", "Nothing selected", results=[ResultData("Scanners", "blocked", description="No scan was selected.")])

        hidden = [s for s in ctx.secrets + list(ctx.headers.values()) if s]
        deadline = time.monotonic() + opts.max_seconds
        runs: list[ScanRun] = []
        for i, scan in enumerate(plan, start=1):
            if ctx.should_cancel():
                return outcome("cancelled", "Cancelled", artifacts=_artifacts(ctx, runs, hidden))
            ctx.progress(f"{scan.label} ({i} of {len(plan)})")
            runs.append(_run_scan(ctx, scan, deadline, web_minutes=opts.web_minutes))
        if ctx.should_cancel():
            return outcome("cancelled", "Cancelled", artifacts=_artifacts(ctx, runs, hidden))

        artifacts = _artifacts(ctx, runs, hidden)
        if mobile_art:
            artifacts.append(mobile_art)
        if pentest_art:
            artifacts.append(pentest_art)
        results, summary = to_results(runs, opts.max_findings)
        if mobile_results:
            results = mobile_results + results
        if pentest_results:
            results = pentest_results + results
        if not any(r.status in ("ok", "skipped") for r in runs) and not mobile_results and not pentest_results:
            return outcome("error", "No scanner could run", artifacts=artifacts, results=results, summary=summary)
        return outcome("completed", None, artifacts=artifacts, results=results, summary=summary)


def _web_scan(ctx: RunContext, opts: SecurityOptions) -> Scan | None:
    if not ctx.target_url.startswith(("http://", "https://")):
        return None
    base = ctx.sandbox_inner_url if ctx.sandbox_network and ctx.sandbox_inner_url else browser_url(ctx.target_url)
    parser = lambda text: P.parse_zap(text, base, ctx.target_url)  # noqa: E731
    return Scan("zap", "Running app", ["zap-baseline.py", "-t", base, "-J", "report.json", "-m", str(opts.web_minutes), "-I"], "/zap/wrk/report.json", parser, scrub=P.scrub_zap, network=ctx.sandbox_network or "default", ok_codes=(0, 1, 2, 3))


def _ensure_image(image: str, ctx: RunContext, label: str) -> str | None:
    """None when ready, else why not."""
    try:
        if docker.run(["image", "inspect", image], timeout=30).returncode == 0:
            return None
        ctx.progress(f"Downloading the {label} scanner (first run only)")
        pulled = docker.run(["pull", "--quiet", image], timeout=settings.sandbox_build_timeout_s)
        return None if pulled.returncode == 0 else redact((pulled.stderr or pulled.stdout)[-300:]) or "Download failed"
    except subprocess.TimeoutExpired:
        return "Download took too long"
    except (docker.DockerError, OSError) as exc:
        return str(exc)


def _start_egress(ctx: RunContext, scan: Scan, scanner_name: str) -> str | None:
    """Start the egress proxy for one scanner on a fresh internal network. Returns the network name,
    or None when it couldn't start (the scan then does not run with open internet)."""
    net, proxy = f"{scanner_name}-net", f"{scanner_name}-egress"
    cfg = ctx.work_dir / f"{scan.key}-egress.json"
    try:
        docker.create_agent_network(net, ctx.product_id)
        cfg.write_text(json.dumps({"hosts": docker.SCANNER_EGRESS[scan.key]}), encoding="utf-8")
        if docker.run(docker.egress_proxy_args(proxy, ctx.product_id), timeout=120).returncode != 0:
            return None
        for src, dest in ((EGRESS_SCRIPT, "/tmp/egress_proxy.py"), (cfg, "/tmp/egress.json")):
            docker.run(["cp", str(src), f"{proxy}:{dest}"], timeout=60)
        if docker.run(["start", proxy], timeout=60).returncode != 0 or docker.run(["network", "connect", "--alias", "egress", net, proxy], timeout=60).returncode != 0:
            return None
        return net
    except (docker.DockerError, OSError, subprocess.TimeoutExpired):
        return None
    finally:
        cfg.unlink(missing_ok=True)


def _copy_source(src: Path, container: str) -> str | None:
    """Stream `src` into `container:/src` as a tar archive via a temp file, skipping heavy dirs to save RAM.
    None when copied, else why not.

    The archive is unpacked at `/` with every name under `src/`: `docker cp` refuses a destination that
    doesn't exist yet, and most scanner images have no /src."""
    skip = set(settings.exclude_dirs) | {".gradle", "Pods", "DerivedData"}
    cli = docker.cli() or "docker"
    with tempfile.TemporaryFile() as tmp:
        with tarfile.open(fileobj=tmp, mode="w") as tf:
            root = tarfile.TarInfo("src")
            root.type, root.mode, root.mtime = tarfile.DIRTYPE, 0o755, int(time.time())
            tf.addfile(root)
            for dirpath, dirnames, filenames in os.walk(src):
                dirnames[:] = [d for d in dirnames if d not in skip]
                rel_dir = Path(dirpath).relative_to(src)
                for fname in filenames:
                    fpath = Path(dirpath) / fname
                    if fpath.is_symlink() or not fpath.is_file():
                        continue
                    try:
                        tf.add(fpath, arcname=f"src/{(rel_dir / fname).as_posix()}", recursive=False)
                    except OSError:
                        continue
        tmp.seek(0)
        proc = subprocess.run([cli, "cp", "-", f"{container}:/"], stdin=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=settings.security_copy_timeout_s, env=docker.env())
    if proc.returncode == 0:
        return None
    return redact(proc.stderr.decode("utf-8", errors="replace").strip()[-300:]) or f"docker cp exit code {proc.returncode}"


def _run_scan(ctx: RunContext, scan: Scan, deadline: float, web_minutes: int = 1) -> ScanRun:
    image = docker.SCANNER_IMAGES[scan.key]
    result = ScanRun(scan, "error")
    started = time.monotonic()
    log = ctx.work_dir / f"{scan.key}.log"
    report = ctx.work_dir / f"{scan.key}.json"
    name = f"agnoguard-sec-{scan.key}-{ctx.run_id.replace('_', '-')}"
    remaining = deadline - time.monotonic()
    if remaining < 30:
        result.status, result.detail = "error", "Out of time before this scan started."
        return result

    problem = _ensure_image(image, ctx, scan.label.lower())
    if problem:
        result.status, result.detail = "error", f"Scanner image unavailable: {problem}"
        return result
    egress_net: str | None = None
    try:
        network = None if scan.network == "default" else scan.network  # None = internet, "none", or the sandbox container ZAP joins
        user = "root" if scan.key == "zap" else None  # ZAP writes its report to /zap/wrk
        if settings.scanner_egress_proxy and network is None and scan.key in docker.SCANNER_EGRESS:
            egress_net = _start_egress(ctx, scan, name)
            if egress_net is None:
                result.status, result.detail = "error", "The egress proxy couldn't start, so the scanner was not run with open internet."
                return result
        _log.info("Starting %s scan for %s (%s)", scan.key, ctx.product_id, ctx.run_id)
        args = docker.scanner_args(name, ctx.product_id, image, scan.command, network=network, volumes=scan.volumes, user=user, memory=_SCANNER_MEMORY.get(scan.key, "1536m"), cap_add=("DAC_OVERRIDE",) if scan.key == "zap" else (), internal_network=egress_net, proxy_host="egress" if egress_net else None)
        created = docker.run(args, timeout=60)
        if created.returncode != 0:
            result.status, result.detail = "error", redact(created.stderr[-300:]) or "Container couldn't be created"
            return result
        if scan.key == "zap":
            wrk = ctx.work_dir / "zap-wrk"
            wrk.mkdir(exist_ok=True)
            docker.run(["cp", str(wrk), f"{name}:/zap/wrk"], timeout=30)
        else:
            problem = _copy_source(ctx.product_root, name)
            if problem:
                result.status, result.detail = "error", f"The source couldn't be copied into the scanner. {problem}"
                return result
        remaining = max(1.0, deadline - time.monotonic())  # downloading and copying used some of it
        limit = min(remaining, settings.security_scanner_timeout_s if scan.key != "zap" else web_minutes * 60 + 240)
        proc = run_process([docker.cli() or "docker", "start", "--attach", name], cwd=ctx.work_dir, log_path=log, timeout_s=limit, should_cancel=ctx.should_cancel, env=docker.env())
        result.log = log
        if proc.cancelled:
            result.status = "cancelled"
        elif proc.timed_out:
            result.status, result.detail = "error", "The scan took too long and was stopped."
        else:
            if scan.report == "-":  # the tool prints its report on stdout, which is the log
                got = SimpleNamespace(returncode=0)
                if log.is_file():
                    report.write_text(log.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
            else:
                got = docker.run(["cp", f"{name}:{scan.report}", str(report)], timeout=60)
            tail = log.read_text(encoding="utf-8", errors="replace")[-600:] if log.exists() else ""
            if proc.exit_code == 128 and scan.key == "osv-scanner":
                result.status, result.detail = "skipped", "No dependency files (requirements.txt, package.json, …) were found."
            elif proc.exit_code not in scan.ok_codes or got.returncode != 0 or not report.is_file():
                result.status, result.detail = "error", redact(tail.strip()) or f"The scanner stopped with exit code {proc.exit_code}."
            else:
                raw = report.read_text(encoding="utf-8", errors="replace")
                found = scan.parse(raw)
                if scan.scrub and found is not None:
                    report.write_text(scan.scrub(raw), encoding="utf-8")
                if found is None:
                    result.status, result.detail = "error", "The scanner's report couldn't be read."
                else:
                    result.status, result.findings, result.report = "ok", found, report
    except (docker.DockerError, OSError, subprocess.TimeoutExpired) as exc:
        result.status, result.detail = "error", redact(str(exc)) or "Docker error"
    finally:
        try:
            docker.run(["rm", "--force", name], timeout=60)
            if egress_net:
                docker.run(["rm", "--force", f"{name}-egress"], timeout=60)
                docker.run(["network", "rm", egress_net], timeout=30)
        except (docker.DockerError, OSError, subprocess.TimeoutExpired):
            pass
        result.seconds = round(time.monotonic() - started, 1)
    return result


def _artifacts(ctx: RunContext, runs: list[ScanRun], hidden: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in runs:
        key = r.scan.key
        for path, name, kind, label in ((r.report, f"{key}.json", "report", f"{r.scan.label} report ({key})"), (r.log, f"{key}.log", "log", f"{key} output")):
            if path and path.is_file():
                art = evidence.store_file(ctx.run_id, path, name, kind, label, secrets=hidden)
                if art:
                    out.append(art)
    return out


# ── Results ──────────────────────────────────────────────────────────────────
_VERSIONS = {k: v.rsplit(":", 1)[-1] for k, v in docker.SCANNER_IMAGES.items()}


def to_results(runs: list[ScanRun], max_findings: int) -> tuple[list[ResultData], dict[str, Any]]:
    results: list[ResultData] = []
    counts = {s: 0 for s in P.SEVERITIES}
    tools: list[dict[str, Any]] = []
    all_found = P.dedupe([f for r in runs if r.status == "ok" for f in r.findings])
    by_tool: dict[str, list[P.Finding]] = {}
    for f in all_found:
        by_tool.setdefault(f.tool, []).append(f)

    for r in runs:
        key, label = r.scan.key, r.scan.label
        code = "SEC-" + key.split("-")[0].upper()
        mine = sorted(by_tool.get(key, []), key=P.rank)
        shown = [f for f in mine if f.severity != "info"]
        info = len(mine) - len(shown)
        tools.append({
            "name": key,
            "version": _VERSIONS.get(key),
            "status": r.status,
            "findings": len(shown),
            "info": info,
            "seconds": r.seconds,
            "command": " ".join(r.scan.command[:4]),
            "detail": r.detail or None,
        })
        if r.status == "cancelled":
            continue
        if r.status in ("error", "blocked"):
            results.append(ResultData(f"{label} ({key})", r.status, code=code, description=f"{label} scan could not run, so nothing was checked here. This is not a pass.", error=r.detail or None, duration_ms=int(r.seconds * 1000)))
            continue
        if r.status == "skipped":
            results.append(ResultData(f"{label} ({key})", "skipped", code=code, description=r.detail))
            continue
        if not shown:
            results.append(ResultData(f"{label}: nothing found", "passed", code=code, description=f"{key} {_VERSIONS.get(key, '')} found no problems" + (f" ({info} informational note(s) in the report)." if info else "."), duration_ms=int(r.seconds * 1000)))
            continue
        for f in shown[:max_findings]:
            counts[f.severity] += 1
            results.append(ResultData(
                name=f"{f.title}"[:200], status="failed", severity=f.severity, code=f.rule[:60], description=f.detail or f"{label} · {key}",
                expected=f.fix or None, actual=f.location or None, error=None,
            ))  # fmt: skip
        for f in shown[max_findings:]:
            counts[f.severity] += 1
        if len(shown) > max_findings:
            results.append(ResultData(f"{label}: more findings", "inconclusive", code=code, description=f"{len(shown) - max_findings} more finding(s) from {key} are not listed here. The full report is in the evidence."))
    total = sum(counts.values())
    summary = {
        **counts,
        "findings": total,
        "failed": total,
        "passed": sum(r.status == "passed" for r in results),
        "errors": sum(r.status in ("error", "blocked") for r in results),
        "tools": tools,
    }
    return results, summary
