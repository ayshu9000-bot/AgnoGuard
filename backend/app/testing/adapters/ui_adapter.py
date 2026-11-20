"""UI testing: AgnoGuard's crawler in a pinned Playwright browser container.

The app's pages run JavaScript we don't trust, so the browser never runs on the host. It runs in
its own container (see docker.browser_args) with the same limits as the sandbox:
- sandbox target: the container joins the app's network and opens http://localhost:<port>;
- live URL: normal Docker network; localhost / 127.0.0.1 are reached via host.docker.internal.

Read-only: links are followed (GET), forms are never submitted, state-changing links are
skipped. Every visited page becomes one result with its screenshot. A page passes only when it
loaded with a status below 400, without uncaught JavaScript errors, console errors or failed
requests to the app itself.
"""

import json
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx
from pydantic import BaseModel, Field, field_validator

from ...config import settings
from ...sandbox import docker
from .. import evidence
from ..redact import redact
from .base import AdapterOutcome, ResultData, RunContext, run_process

TOOL = "playwright"
TOOL_VERSION = docker.PLAYWRIGHT_VERSION
CRAWLER = Path(__file__).with_name("ui_crawler.py")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_SHOT_BYTES = 5 * 1024 * 1024


class UiTestOptions(BaseModel):
    max_pages: int = Field(15, ge=1, le=50, alias="maxPages")
    max_depth: int = Field(3, ge=0, le=5, alias="maxDepth")
    max_seconds: int = Field(180, ge=30, le=600, alias="maxSeconds")
    page_timeout_seconds: int = Field(20, ge=5, le=60, alias="pageTimeoutSeconds")
    start_path: str = Field("/", alias="startPath", max_length=300)

    model_config = {"populate_by_name": True}

    @field_validator("start_path")
    @classmethod
    def valid_path(cls, v: str) -> str:
        v = v.strip() or "/"
        if not v.startswith("/") or v.startswith("//") or any(c.isspace() for c in v):
            raise ValueError("Start page must be a path like /, /shop or /login.")
        return v


def browser_url(url: str) -> str:
    """A live URL as seen from inside a container: the host's localhost is host.docker.internal."""
    u = urlparse(url)
    if u.hostname in ("localhost", "127.0.0.1", "::1"):
        netloc = "host.docker.internal" + (f":{u.port}" if u.port else "")
        return urlunparse(u._replace(netloc=netloc))
    return url


class UiAdapter:
    capability = "ui"
    tool = TOOL

    def version(self) -> str:
        return TOOL_VERSION

    def run(self, ctx: RunContext) -> AdapterOutcome:
        outcome = lambda status, detail=None, **kw: AdapterOutcome(status=status, tool=TOOL, tool_version=TOOL_VERSION, detail=detail, **kw)  # noqa: E731
        opts = UiTestOptions.model_validate(ctx.options)

        available, why = docker.status()
        if not available:
            return outcome("blocked", why, results=[ResultData("Browser", "blocked", description="UI tests run the browser in Docker. " + why)])
        if not _reachable(ctx.target_url, ctx.headers):
            return outcome("blocked", "Target unreachable", results=[ResultData("Target reachability", "blocked", description=f"No response from {ctx.target_url}")])

        # Prepare the pinned browser image once (downloads about 2 GB), with the build time limit.
        try:
            if docker.run(["image", "inspect", docker.BROWSER_IMAGE], timeout=30).returncode != 0:
                ctx.progress("Downloading the browser (first run only)")
                context = ctx.work_dir / "browser-image"
                context.mkdir()
                (context / "Dockerfile").write_text(docker.BROWSER_DOCKERFILE, encoding="utf-8")
                built = docker.run(docker.browser_build_args(context), timeout=settings.sandbox_build_timeout_s)
                if built.returncode != 0:
                    return outcome("error", "Browser couldn't be downloaded", results=[ResultData("Browser", "error", error=redact((built.stderr or built.stdout)[-1500:]))])
        except subprocess.TimeoutExpired:
            return outcome("error", "Downloading the browser took too long")

        base = ctx.sandbox_inner_url if ctx.sandbox_network and ctx.sandbox_inner_url else browser_url(ctx.target_url)
        work = ctx.work_dir
        config = {
            "baseUrl": base,
            "startPath": opts.start_path,
            "maxPages": opts.max_pages,
            "maxDepth": opts.max_depth,
            "maxSeconds": opts.max_seconds,
            "pageTimeoutSeconds": opts.page_timeout_seconds,
            "outDir": "/tmp/agnoguard-out",
        }
        (work / "config-public.json").write_text(json.dumps({**config, "headers": sorted(ctx.headers)}, indent=2), encoding="utf-8")
        config_path = work / "config.json"  # with header values; deleted with the work folder and the container
        config_path.write_text(json.dumps({**config, "headers": ctx.headers}), encoding="utf-8")

        name = f"agnoguard-ui-{ctx.run_id.replace('_', '-')}"
        ctx.progress("Opening pages")
        try:
            created = docker.run(docker.browser_args(name, ctx.product_id, ctx.sandbox_network), timeout=60)
            if created.returncode != 0:
                return outcome("error", "Browser couldn't start", results=[ResultData("Browser", "error", error=redact(created.stderr[-1500:]))])
            for src, dest in ((CRAWLER, "/tmp/ui_crawler.py"), (config_path, "/tmp/agnoguard-ui.json")):
                if docker.run(["cp", str(src), f"{name}:{dest}"], timeout=60).returncode != 0:
                    return outcome("error", "Browser couldn't start")
            proc = run_process(
                [docker.cli() or "docker", "start", "--attach", name], cwd=work, log_path=work / "browser.log",
                timeout_s=opts.max_seconds + 120, should_cancel=ctx.should_cancel, env=docker.env(),
            )  # fmt: skip
            got = docker.run(["cp", f"{name}:/tmp/agnoguard-out", str(work / "out")], timeout=120)
        except (docker.DockerError, OSError, subprocess.TimeoutExpired) as exc:
            return outcome("error", "Browser error", results=[ResultData("Browser", "error", error=redact(str(exc)))])
        finally:
            config_path.unlink(missing_ok=True)
            try:
                docker.run(["rm", "--force", name], timeout=60)
            except (docker.DockerError, OSError, subprocess.TimeoutExpired):
                pass

        hidden = ctx.secrets + list(ctx.headers.values())
        artifacts = [a for a in (
            evidence.store_file(ctx.run_id, work / "config-public.json", "ui-config.json", "config", "Crawl settings", secrets=hidden),
            evidence.store_file(ctx.run_id, work / "browser.log", "browser.log", "log", "Browser output", secrets=hidden),
        ) if a]  # fmt: skip
        if proc.cancelled:
            return outcome("cancelled", "Cancelled", artifacts=artifacts)
        if proc.timed_out:
            return outcome("error", "Browser didn't stop in time", artifacts=artifacts)
        results_file = work / "out" / "results.json"
        if got.returncode != 0 or not results_file.is_file():
            tail = (work / "browser.log").read_text(encoding="utf-8", errors="replace")[-1500:] if (work / "browser.log").exists() else ""
            return outcome("error", "Browser failed", artifacts=artifacts, results=[ResultData("Browser", "error", error=redact(tail))])

        try:
            data = json.loads(results_file.read_text(encoding="utf-8"))
        except ValueError:
            return outcome("error", "Browser output unreadable", artifacts=artifacts)
        shots = _store_screenshots(ctx.run_id, work / "out", data.get("pages") or [])
        artifacts += list(shots.values())
        artifacts.append(evidence.store_text(ctx.run_id, "ui-results.json", json.dumps(_public_paths(data, base, ctx.target_url), indent=2), "report", "Pages visited", secrets=hidden))
        results, summary = to_results(data, shots)
        if not data.get("pages"):
            return outcome("error", "No pages opened", artifacts=artifacts, summary=summary, results=[ResultData("Crawl", "error", error="The browser opened no pages. Nothing was tested.")])
        summary["browser"] = data.get("browser")
        return outcome("completed", None, results=results, summary=summary, artifacts=artifacts)


def _store_screenshots(run_id: str, out: Path, pages: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Copy real PNGs only (checked by signature and size) into the run's evidence."""
    stored: dict[str, dict[str, Any]] = {}
    for i, p in enumerate(pages, start=1):
        name = p.get("screenshot")
        if not isinstance(name, str) or name != f"shot-{i:02d}.png":
            continue
        src = out / name
        if not src.is_file() or src.stat().st_size > MAX_SHOT_BYTES:
            continue
        with open(src, "rb") as fh:
            if fh.read(8) != PNG_MAGIC:
                continue
        art = evidence.store_file(run_id, src, f"ui-{name}", "screenshot", f"Screenshot · {p.get('path', '/')}"[:120], sanitize=False)
        if art:
            stored[name] = art
    return stored


def _public_paths(data: dict[str, Any], inner_base: str, public_base: str) -> dict[str, Any]:
    """The crawl as the owner knows the app: sandbox-internal addresses replaced by the app's URL."""
    text = json.dumps(data).replace(inner_base.rstrip("/"), public_base.rstrip("/"))
    return json.loads(text)


# ── Results ──────────────────────────────────────────────────────────────────
def to_results(data: dict[str, Any], shots: dict[str, dict[str, Any]]) -> tuple[list[ResultData], dict[str, Any]]:
    results: list[ResultData] = []
    counts = {"pages": 0, "brokenPages": 0, "jsErrors": 0, "failedRequests": 0, "forms": 0}
    for p in data.get("pages") or []:
        counts["pages"] += 1
        path = str(p.get("path") or "/")
        status = p.get("status")
        problems: list[str] = []
        severity = None
        code = None

        def worse(level: str, c: str) -> None:
            nonlocal severity, code
            order = {"low": 1, "medium": 2, "high": 3}
            if severity is None or order[level] > order[severity]:
                severity, code = level, c

        if p.get("error"):
            problems.append(f"Didn't load: {p['error']}")
            worse("high", "UI-LOAD")
            counts["brokenPages"] += 1
        elif isinstance(status, int) and status >= 400:
            problems.append(f"HTTP {status}" + (f" (linked from {p['linkedFrom']})" if p.get("linkedFrom") else ""))
            worse("high" if status >= 500 else "medium", "UI-HTTP")
            counts["brokenPages"] += 1
        page_errors = [str(e) for e in p.get("pageErrors") or []]
        console = [str(e) for e in p.get("consoleErrors") or []]
        if page_errors:
            problems.append(f"{len(page_errors)} uncaught JavaScript error(s)")
            worse("medium", "UI-JS")
        if console:
            problems.append(f"{len(console)} console error(s)")
            worse("low", "UI-CONSOLE")
        own_failed = [f for f in p.get("failedRequests") or [] if f.get("sameOrigin")]
        if own_failed:
            problems.append(f"{len(own_failed)} failed request(s) to the app")
            worse("medium" if any(int(f.get("status") or 0) >= 500 for f in own_failed) else "low", "UI-REQ")
        counts["jsErrors"] += len(page_errors)
        counts["failedRequests"] += len(own_failed)
        counts["forms"] += int(p.get("forms") or 0)

        lines = []
        if page_errors:
            lines += ["Uncaught errors:"] + [f"  {e}" for e in page_errors]
        if console:
            lines += ["Console errors:"] + [f"  {e}" for e in console]
        if own_failed:
            lines += ["Failed requests:"] + [f"  {f.get('status') or f.get('error')}  {f.get('url')}" for f in own_failed]
        other_failed = [f for f in p.get("failedRequests") or [] if not f.get("sameOrigin")]
        if other_failed:
            lines += [f"Other sites (not counted): {len(other_failed)} failed request(s)"]

        shot = shots.get(str(p.get("screenshot")))
        title = p.get("title")
        results.append(ResultData(
            name=f"Page {path}",
            status="failed" if problems else "passed",
            severity=severity,
            code=code,
            description=(f"“{title}” · " if title else "") + (f"loaded in {p['loadMs']} ms" if p.get("loadMs") is not None else "did not load")
                        + (f" · {p.get('links', 0)} links, {p.get('forms', 0)} forms" if not p.get("error") else ""),
            expected="Loads with status < 400, no JavaScript errors, no failed requests to the app",
            actual="; ".join(problems) if problems else f"HTTP {status}",
            error="\n".join(redact(line) or "" for line in lines) or None,
            evidence=[shot["name"]] if shot else [],
            screenshot=shot["name"] if shot else None,
            duration_ms=p.get("loadMs"),
        ))  # fmt: skip

    skipped = data.get("skipped") or {}
    if counts["forms"]:
        results.append(ResultData(
            name="Forms", status="skipped", code="UI-FORMS",
            description=f"{counts['forms']} form(s) found. Forms are never submitted by this check, so they weren't tested.",
        ))  # fmt: skip
    if skipped.get("stateful"):
        results.append(ResultData(
            name="Links not opened", status="skipped", code="UI-SKIP",
            description="These links look like they change data (log out, delete, …), so they weren't opened:\n" + "\n".join(skipped["stateful"]),
        ))  # fmt: skip
    if data.get("stoppedBy") in ("maxPages", "time") and skipped.get("overLimit"):
        why = "page limit" if data["stoppedBy"] == "maxPages" else "time limit"
        results.append(ResultData(
            name="Pages not visited", status="inconclusive", code="UI-LIMIT",
            description=f"Stopped at the {why}; {skipped['overLimit']} more page(s) were found but not opened.",
        ))  # fmt: skip

    summary = {
        **counts,
        "passed": sum(r.status == "passed" for r in results),
        "failed": sum(r.status == "failed" for r in results),
        "errors": 0,
        "stoppedBy": data.get("stoppedBy"),
        "externalLinks": skipped.get("external", 0),
    }
    return results, summary


def _reachable(url: str, headers: dict[str, str]) -> bool:
    try:
        httpx.get(url, headers=headers, timeout=10, follow_redirects=False)
        return True
    except httpx.HTTPError:
        return False
