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
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse, urlunparse

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

from ... import ai_client, ai_settings
from ...config import settings
from ...sandbox import docker
from .. import coverage as coverage_of
from ...products import mobile
from .. import evidence, needs_input
from ..redact import redact
from . import ui_browser_use
from .base import AdapterOutcome, ResultData, RunContext
from .ui_journeys import Ask, BrowserSession, Cancelled, Journey, journey_results, plan, run_journey

# Tests set this to a scripted model; real runs use the AI key in backend/.env.
ASK: Ask | None = None
JOURNEY_SHOT = re.compile(r"^j\d{2}-\d{2}\.png$")
BU_SHOT = ui_browser_use.SHOT_NAME
MAX_JOURNEY_SHOTS = 80


def _default_ask(system: str, prompt: str) -> str:
    return ai_client.chat(system, prompt, max_tokens=400, timeout_s=60)[0]


def _redact_known(text: str, hidden: list[str]) -> str:
    for s in sorted(hidden, key=len, reverse=True):
        text = text.replace(s, "[REDACTED]")
    return text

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
    # AI journeys (uses the AI key in backend/.env). Forms are only submitted with approval.
    journeys: bool = True
    max_journeys: int = Field(3, ge=1, le=5, alias="maxJourneys")
    max_steps: int = Field(10, ge=3, le=20, alias="maxSteps")
    journey_seconds: int = Field(300, ge=60, le=900, alias="journeySeconds")
    goals: list[str] = Field(default_factory=list, max_length=5)
    allow_form_submit: bool = Field(False, alias="allowFormSubmit")
    # Open the screens of a single-page app by clicking safe controls (never log out, delete, send or submit).
    explore: bool = True
    max_clicks: int = Field(25, ge=0, le=100, alias="maxClicks")
    # Which AI agent runs the journeys; None = AGNOGUARD_UI_AGENT (Browser Use by default).
    agent: Literal["browser-use", "agnoguard"] | None = None

    model_config = {"populate_by_name": True}

    @field_validator("start_path")
    @classmethod
    def valid_path(cls, v: str) -> str:
        v = v.strip() or "/"
        if not v.startswith("/") or v.startswith("//") or any(c.isspace() for c in v):
            raise ValueError("Start page must be a path like /, /shop or /login.")
        return v

    @field_validator("goals")
    @classmethod
    def valid_goals(cls, v: list[str]) -> list[str]:
        goals = [" ".join(g.split()) for g in v if g and g.strip()]
        if any(len(g) > 200 for g in goals):
            raise ValueError("Keep each journey under 200 characters.")
        return goals

    def needs_approval(self) -> bool:
        return self.journeys and self.allow_form_submit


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
        native_app = ctx.discovery.get("applicationType") in ("mobile-app", "mobile-artifact") or str(ctx.discovery.get("sourceType") or "").lower() in ("apk", "aab", "ipa")
        # A hybrid app with a running web part is tested in the browser; the emulator tests its Android build.
        has_web_address = ctx.target_url.startswith(("http://", "https://"))  # never "mobile app" or another label
        if native_app and not (mobile.web_part(ctx.discovery) and has_web_address):
            from . import mobile_ui_adapter

            return mobile_ui_adapter.run_mobile_ui(ctx)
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
        hidden = [s for s in ctx.secrets + list(ctx.headers.values()) if s]
        # Journeys need the AI model; without a key they're reported as skipped, never as passed.
        ask = ASK or (_default_ask if ai_settings.get_api_key() else None)
        use_journeys = opts.journeys and ask is not None
        # Browser Use runs the journeys in its own container after the crawl; AgnoGuard's own step loop
        # is used when chosen, or for addresses Browser Use can't be guarded on (HTTPS).
        engine = opts.agent or settings.ui_agent
        bu_reason = ui_browser_use.supported(ctx.target_url) if use_journeys and engine == "browser-use" else None
        use_bu = use_journeys and engine == "browser-use" and bu_reason is None
        planned: list[Journey] = []
        config = {
            "baseUrl": base,
            "startPath": opts.start_path,
            "maxPages": opts.max_pages,
            "maxDepth": opts.max_depth,
            "maxSeconds": opts.max_seconds,
            "pageTimeoutSeconds": opts.page_timeout_seconds,
            "outDir": "/tmp/agnoguard-out",
            "journeys": use_journeys,
            "allowFormSubmit": use_journeys and opts.allow_form_submit and not use_bu,
            # A sign-in, code or CAPTCHA the crawler can't pass stops the run and waits for the owner.
            "rules": needs_input.crawler_rules(),
            "explore": opts.explore and opts.max_clicks > 0,
            "exploreClicks": opts.max_clicks,
            "exploreRules": json.loads((Path(__file__).resolve().parent.parent / "explore_rules.json").read_text(encoding="utf-8")),
            "pauseOnInput": settings.pause_for_input,
            "skipWalls": ctx.skip_walls,
            "resume": ctx.resuming,
            "resumeFrom": "/tmp/agnoguard-resume" if ctx.resuming else None,
        }
        public_login = {"configured": True, "loginPath": ctx.login.get("login_path") or opts.start_path} if ctx.login else {"configured": False}
        (work / "config-public.json").write_text(json.dumps({**config, "headers": sorted(ctx.headers), "login": public_login}, indent=2), encoding="utf-8")
        config_path = work / "config.json"  # with header values and the login; deleted with the work folder and the container
        config_path.write_text(json.dumps({**config, "headers": ctx.headers, "login": ctx.login, "input": ctx.input_values}), encoding="utf-8")

        name = f"agnoguard-ui-{ctx.run_id.replace('_', '-')}"
        ctx.progress("Opening pages")
        records: list[dict[str, Any]] = []
        journey_note: str | None = None
        cancelled = timed_out = False
        try:
            created = docker.run(docker.browser_args(name, ctx.product_id, ctx.sandbox_network), timeout=60)
            if created.returncode != 0:
                return outcome("error", "Browser couldn't start", results=[ResultData("Browser", "error", error=redact(created.stderr[-1500:]))])
            for src, dest in ((CRAWLER, "/tmp/ui_crawler.py"), (config_path, "/tmp/agnoguard-ui.json")):
                if docker.run(["cp", str(src), f"{name}:{dest}"], timeout=60).returncode != 0:
                    return outcome("error", "Browser couldn't start")
            if ctx.resuming:  # the pages done so far, what is left and the browser's cookies go back in
                saved_out = work / "resume-out"
                if not needs_input.restore(ctx.run_id, saved_out):
                    return outcome("error", "The saved state of this run is gone", results=[ResultData("Continue", "error", error="The run stopped for input, but its saved state was deleted. Start the check again.")])
                if docker.run(["cp", str(saved_out) + "/.", f"{name}:/tmp/agnoguard-resume"], timeout=120).returncode != 0:
                    return outcome("error", "Browser couldn't start")
            session = BrowserSession([docker.cli() or "docker", "start", "--attach", "--interactive", name], work / "browser.log", docker.env())
            try:
                ready = session.receive(opts.max_seconds + 120, ctx.should_cancel)  # the crawl; None = finished without journeys
                if use_journeys and ready and ready.get("type") == "ready":
                    if use_bu:
                        planned, journey_note = self._plan(ctx, opts, session, ready, ask, hidden)
                    else:
                        records, journey_note = self._journeys(ctx, opts, session, ready, ask, hidden)
            except Cancelled:
                cancelled = True
                session.kill()
            except TimeoutError:
                timed_out = True
                session.kill()
            finally:
                session.finish(timeout_s=30)
            got = docker.run(["cp", f"{name}:/tmp/agnoguard-out", str(work / "out")], timeout=120)
        except (docker.DockerError, OSError, subprocess.TimeoutExpired) as exc:
            return outcome("error", "Browser error", results=[ResultData("Browser", "error", error=redact(str(exc)))])
        finally:
            config_path.unlink(missing_ok=True)
            try:
                docker.run(["rm", "--force", name], timeout=60)
            except (docker.DockerError, OSError, subprocess.TimeoutExpired):
                pass

        artifacts = [a for a in (
            evidence.store_file(ctx.run_id, work / "config-public.json", "ui-config.json", "config", "Crawl settings", secrets=hidden),
            evidence.store_file(ctx.run_id, work / "browser.log", "browser.log", "log", "Browser output", secrets=hidden),
        ) if a]  # fmt: skip
        if cancelled:
            return outcome("cancelled", "Cancelled", artifacts=artifacts)
        if timed_out:
            return outcome("error", "Browser didn't stop in time", artifacts=artifacts)
        results_file = work / "out" / "results.json"
        if got.returncode != 0 or not results_file.is_file():
            tail = (work / "browser.log").read_text(encoding="utf-8", errors="replace")[-1500:] if (work / "browser.log").exists() else ""
            return outcome("error", "Browser failed", artifacts=artifacts, results=[ResultData("Browser", "error", error=redact(tail))])

        try:
            data = json.loads(results_file.read_text(encoding="utf-8"))
        except ValueError:
            return outcome("error", "Browser output unreadable", artifacts=artifacts)
        wait = needs_input.need_from_crawler(data.get("paused"))
        if wait:  # stop here: save where we are; the run continues when the owner answers
            needs_input.save_pause(ctx.run_id, work / "out")
            wall_shot = work / "out" / "shot-wall.png"
            if wait["screenshot"] and wall_shot.is_file() and wall_shot.stat().st_size <= MAX_SHOT_BYTES:
                with open(wall_shot, "rb") as fh:
                    if fh.read(8) == PNG_MAGIC:
                        art = evidence.store_file(ctx.run_id, wall_shot, "ui-shot-wall.png", "screenshot", "Screenshot · where it stopped", sanitize=False)
                        if art:
                            artifacts.append(art)
            return outcome("needs-input", wait["reason"], artifacts=artifacts, pause=wait)
        shots = _store_screenshots(ctx.run_id, work / "out", data.get("pages") or [])
        artifacts += list(shots.values())
        login_shot = _store_login_screenshot(ctx.run_id, work / "out", data.get("login"))
        if login_shot:
            artifacts.append(login_shot)
            shots["shot-login.png"] = login_shot
        artifacts.append(evidence.store_text(ctx.run_id, "ui-results.json", json.dumps(_public_paths(data, base, ctx.target_url), indent=2), "report", "Pages visited", secrets=hidden))
        results, summary = to_results(data, shots, login_note=ctx.login_note)
        if not data.get("pages"):
            return outcome("error", "No pages opened", artifacts=artifacts, summary=summary, results=[ResultData("Crawl", "error", error="The browser opened no pages. Nothing was tested.")])
        summary["browser"] = data.get("browser")

        bu_usage: dict[str, Any] = {}
        if use_bu and planned:
            try:
                records, bu_note, bu_usage = ui_browser_use.run(ctx, planned, opts.max_steps, opts.journey_seconds, opts.allow_form_submit, hidden)
            except Cancelled:
                return outcome("cancelled", "Cancelled", artifacts=artifacts)
            journey_note = journey_note or bu_note
            artifacts += [a for a in (
                evidence.store_file(ctx.run_id, work / "out" / "bu-gateway.json", "ui-gateway.json", "log", "Browser Use: every request it sent", secrets=hidden),
                evidence.store_file(ctx.run_id, work / "browser-use.log", "browser-use.log", "log", "Browser Use output", secrets=hidden),
            ) if a]  # fmt: skip
        if bu_reason:
            results.append(ResultData("Browser Use", "skipped", code="UI-AGENT", description=bu_reason + " AgnoGuard's own journey steps were used instead."))

        # Journeys: results, step screenshots and the step log as evidence.
        if opts.journeys and not use_journeys:
            results.append(ResultData("AI journeys", "skipped", code="UI-AI", description="No AI key in backend/.env, so no journeys were run. Add AGNOGUARD_AI_API_KEY to use them."))
        elif journey_note:
            results.append(ResultData("AI journeys", "inconclusive", code="UI-AI", description=journey_note))
        if records:
            jshots = _store_journey_shots(ctx.run_id, work / "out", records)
            artifacts += list(jshots.values())
            results += journey_results(records, jshots)
            public = _public_paths({"journeys": records}, base, ctx.target_url)
            artifacts.append(evidence.store_text(ctx.run_id, "ui-journeys.json", json.dumps(public, indent=2), "report", "AI journeys (steps)", secrets=hidden))
        # How much of the app was really reached, and one honest outcome (never "passed" just because the tool finished).
        login_gap = any(r.code == "UI-LOGIN" and r.status in ("blocked", "inconclusive") for r in results)
        cov = coverage_of.build(data, records, bool(opts.journeys), use_journeys, journey_note, login_gap)
        results.append(coverage_of.result(cov))
        result_outcome = coverage_of.outcome(results, cov)
        jr = [r for r in results if r.name.startswith("Journey: ")]
        summary.update({
            "coverage": cov,
            "outcome": result_outcome,
            "outcomeLabel": guidance_outcome_label(result_outcome),
            "journeys": len(jr),
            "journeysPassed": sum(r.status == "passed" for r in jr),
            "journeysFailed": sum(r.status == "failed" for r in jr),
            "passed": sum(r.status == "passed" for r in results),
            "failed": sum(r.status == "failed" for r in results),
            "aiModel": ai_settings.get_model() if records else None,
            "aiAgent": ("browser-use" if use_bu else "agnoguard") if use_journeys else None,
            "formSubmitsAllowed": bool(use_journeys and opts.allow_form_submit),
            **bu_usage,
        })  # fmt: skip
        return outcome("completed", None, results=results, summary=summary, artifacts=artifacts)

    def _plan(self, ctx: RunContext, opts: UiTestOptions, session: BrowserSession, ready: dict[str, Any], ask: Ask, hidden: list[str]) -> tuple[list[Journey], str | None]:
        """The owner's goals, or journeys the AI plans from the crawl and the start page."""
        clean = lambda text: redact(_redact_known(text, hidden), limit=50_000) or ""  # noqa: E731
        ctx.progress("Planning AI journeys")
        if opts.goals:
            return [Journey(name=g[:60], goal=g, startPath=opts.start_path) for g in opts.goals[: opts.max_journeys]], None
        home = session.send({"cmd": "open", "path": opts.start_path}, 60, ctx.should_cancel)
        if not home or home.get("type") != "state":
            return [], "The browser couldn't open the start page for planning."
        try:
            journeys = plan(ask, ctx.discovery, ready.get("pages") or [], home, opts.max_journeys, clean)
        except RuntimeError as exc:
            return [], f"The AI model couldn't be used: {exc}"
        except (ValueError, ValidationError):
            return [], "The AI didn't return a usable plan, so no journeys were run."
        return (journeys, None) if journeys else ([], "The AI suggested no journeys.")

    def _journeys(self, ctx: RunContext, opts: UiTestOptions, session: BrowserSession, ready: dict[str, Any], ask: Ask, hidden: list[str]) -> tuple[list[dict[str, Any]], str | None]:
        """AgnoGuard's own step loop: plan (or take the owner's goals), then run each journey within the time limit."""
        clean = lambda text: redact(_redact_known(text, hidden), limit=50_000) or ""  # noqa: E731
        deadline = time.monotonic() + opts.journey_seconds
        journeys, note = self._plan(ctx, opts, session, ready, ask, hidden)
        if not journeys:
            return [], note
        records = []
        for i, journey in enumerate(journeys, start=1):
            if time.monotonic() > deadline:
                records.append({"name": journey.name, "goal": journey.goal, "startPath": journey.start_path, "steps": [], "problems": [], "blocked": [], "screenshots": [], "end": "time", "note": None})
                continue
            ctx.progress(f"AI journey {i} of {len(journeys)}: {journey.name}")
            records.append(run_journey(ask, session, i, journey, opts.max_steps, deadline, opts.allow_form_submit, clean, ctx.should_cancel))
        return records, None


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


def _store_journey_shots(run_id: str, out: Path, records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Journey screenshots: real PNGs (our step loop) or JPEGs (Browser Use) with our own names only."""
    stored: dict[str, dict[str, Any]] = {}
    for rec in records:
        for name in rec.get("screenshots") or []:
            if len(stored) >= MAX_JOURNEY_SHOTS or not isinstance(name, str) or name in stored:
                continue
            magic = PNG_MAGIC if JOURNEY_SHOT.match(name) else ui_browser_use.JPEG_MAGIC if BU_SHOT.match(name) else None
            if magic is None:
                continue
            src = out / name
            if not src.is_file() or src.stat().st_size > MAX_SHOT_BYTES:
                continue
            with open(src, "rb") as fh:
                if not fh.read(8).startswith(magic):
                    continue
            art = evidence.store_file(run_id, src, f"ui-{name}", "screenshot", f"Journey · {rec.get('name', '')}"[:120], sanitize=False)
            if art:
                stored[name] = art
    return stored


def _public_paths(data: dict[str, Any], inner_base: str, public_base: str) -> dict[str, Any]:
    """The crawl as the owner knows the app: sandbox-internal addresses replaced by the app's URL."""
    text = json.dumps(data).replace(inner_base.rstrip("/"), public_base.rstrip("/"))
    return json.loads(text)


# ── Results ──────────────────────────────────────────────────────────────────
def _store_login_screenshot(run_id: str, out: Path, login: dict[str, Any] | None) -> dict[str, Any] | None:
    if not login or login.get("screenshot") != "shot-login.png":
        return None
    src = out / "shot-login.png"
    if not src.is_file() or src.stat().st_size > MAX_SHOT_BYTES:
        return None
    with open(src, "rb") as fh:
        if fh.read(8) != PNG_MAGIC:
            return None
    return evidence.store_file(run_id, src, "ui-shot-login.png", "screenshot", "Screenshot · after signing in", sanitize=False)


def login_results(data: dict[str, Any], shots: dict[str, dict[str, Any]], login_note: str | None = None) -> list[ResultData]:
    """What happened with signing in: passed, blocked (refused or not found), or not set while pages ask for it."""
    login = data.get("login")
    shot = shots.get("shot-login.png")
    walls = sorted({str(p.get("path") or "/") for p in data.get("pages") or [] if p.get("asksLogin")})
    if login and login.get("configured"):
        if login.get("ok"):
            return [ResultData(
                name="Login", status="passed", code="UI-LOGIN",
                description=f"Signed in with the test account on {login.get('loginPath')}; the pages after it were tested signed in (landed on {login.get('finalPath')}).",
                evidence=[shot["name"]] if shot else [], screenshot=shot["name"] if shot else None,
            )]  # fmt: skip
        return [ResultData(
            name="Login", status="blocked", severity="high", code="UI-LOGIN",
            description="Login failed, so only the pages open without signing in were tested.",
            expected="Signed in with the product's test login", actual=str(login.get("reason") or "Login failed"),
            evidence=[shot["name"]] if shot else [], screenshot=shot["name"] if shot else None,
        )]  # fmt: skip
    if walls:
        why = login_note or "No test login is set for this product."
        return [ResultData(
            name="Needs a test login", status="blocked", code="UI-LOGIN",
            description=f"{why} These pages ask for a password, so what is behind them was not tested:\n" + "\n".join(walls[:20])
                        + "\nAdd a username and password under the product's Test login to test them.",
        )]  # fmt: skip
    return []


def to_results(data: dict[str, Any], shots: dict[str, dict[str, Any]], login_note: str | None = None) -> tuple[list[ResultData], dict[str, Any]]:
    results: list[ResultData] = login_results(data, shots, login_note)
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
            description=f"{counts['forms']} form(s) found. The page crawl never submits forms. AI journeys can, with approval.",
        ))  # fmt: skip
    blocked = data.get("blocked") or []
    if blocked:
        results.append(ResultData(
            name="Requests stopped", status="skipped", code="UI-GUARD",
            description="Pages tried to send these data-changing requests. AgnoGuard stopped them (read-only run):\n"
                        + "\n".join(f"{b.get('method')} {b.get('url')}" for b in blocked[:20]),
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
        "blockedRequests": len(blocked),
    }
    return results, summary


def guidance_outcome_label(code: str) -> str:
    from ... import guidance

    return guidance.catalog()["coverage"]["outcomes"][code]


def _reachable(url: str, headers: dict[str, str]) -> bool:
    try:
        httpx.get(url, headers=headers, timeout=10, follow_redirects=False)
        return True
    except httpx.HTTPError:
        return False
