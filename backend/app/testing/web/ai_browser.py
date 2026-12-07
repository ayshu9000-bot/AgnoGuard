"""AI journeys with Browser Use (https://github.com/browser-use/browser-use), the open-source browser agent.

Browser Use's model writes Python that runs next to the browser, so it gets its own container on a
network with one other machine: AgnoGuard's gateway (ai_browser_gateway.py). The gateway lets through only
the app under test (read-only unless the owner approved form submits) and the model relay; the AI
key stays in the backend (llm_proxy.py), the agent gets a one-time run token.

What decides a journey is the gateway's request log, which the agent can't touch: a 5xx from the app
or an app that doesn't answer fails it; "passed" needs the agent's own success AND at least one page
of the app seen loading AND no problems. Everything the agent says is shown as its account only.
"""

import base64
import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ... import ai_settings, llm_proxy
from ...config import settings
from ...sandbox import docker
from ..redact import redact
from ..base import RunContext
from ..web.journeys import BrowserSession, Cancelled, Journey

GATEWAY_SCRIPT = Path(__file__).with_name("ai_browser_gateway.py")
AGENT_SCRIPT = Path(__file__).with_name("ai_browser_agent.py")
LLM_PATH = "/api/v1/llm-proxy/v1/chat/completions"
LLM_UPSTREAM_PORT: int | None = None  # tests point this at their own relay; real runs use settings.api_port
JPEG_MAGIC = b"\xff\xd8\xff"
MAX_SHOT_BYTES = 5 * 1024 * 1024
SHOT_NAME = re.compile(r"^bu-j\d{2}\.jpg$")


def supported(target_url: str) -> str | None:
    """None when Browser Use can test this address; otherwise why not. HTTPS can't be checked
    request by request by the gateway, so it isn't used there."""
    u = urlparse(target_url)
    if u.scheme != "http":
        return "Browser Use journeys need a plain-HTTP address (the sandbox, or an http Live URL)."
    return None


def _target(target_url: str) -> tuple[dict[str, Any], dict[str, Any]]:
    u = urlparse(target_url)
    host = (u.hostname or "").lower()
    port = u.port or 80
    upstream = "host.docker.internal" if host in ("localhost", "127.0.0.1", "::1") else host  # the sandbox's 127.0.0.1 port
    return {"scheme": "http", "host": host, "port": port}, {"host": upstream, "port": port}


def ensure_image(ctx: RunContext) -> str | None:
    """Build the pinned Browser Use image once (about 2.3 GB). Returns an error message or None."""
    try:
        if docker.run(["image", "inspect", docker.BROWSER_USE_IMAGE], timeout=30).returncode == 0:
            return None
        ctx.progress("Downloading Browser Use (first run only)")
        folder = ctx.work_dir / "browser-use-image"
        folder.mkdir(exist_ok=True)
        (folder / "Dockerfile").write_text(docker.BROWSER_USE_DOCKERFILE, encoding="utf-8")
        built = docker.run(docker.browser_use_build_args(folder), timeout=settings.sandbox_build_timeout_s)
        return None if built.returncode == 0 else "Browser Use couldn't be downloaded"
    except subprocess.TimeoutExpired:
        return "Downloading Browser Use took too long"


def run(ctx: RunContext, journeys: list[Journey], max_steps: int, journey_seconds: int, allow_writes: bool, hidden: list[str]) -> tuple[list[dict[str, Any]], str | None, dict[str, Any]]:
    """Run the journeys. Returns (records in journeys' shape, a note when nothing could run, usage)."""
    clean = lambda text: redact(_hide(text or "", hidden), limit=20_000) or ""  # noqa: E731
    if err := ensure_image(ctx):
        return [], err, {}
    target, upstream = _target(ctx.target_url)
    tag = ctx.run_id.replace("_", "-")
    net, gw, agent = f"agnoguard-{tag}-bunet", f"agnoguard-{tag}-gw", f"agnoguard-{tag}-bu"
    total_s = len(journeys) * (journey_seconds + 60) + 180
    token = llm_proxy.issue(ctx.run_id, max_calls=len(journeys) * (max_steps + 3), ttl_s=total_s + 300)
    events: list[dict[str, Any]] = []
    gateway_log: list[dict[str, Any]] = []
    note = None
    work = ctx.work_dir
    try:
        docker.create_agent_network(net, ctx.product_id)
        gw_cfg = work / "gw.json"
        gw_cfg.write_text(json.dumps({
            "target": target, "upstream": upstream, "allowWrites": allow_writes, "headers": ctx.headers,
            "llm": {"host": "host.docker.internal", "port": LLM_UPSTREAM_PORT or settings.api_port, "path": LLM_PATH},
        }), encoding="utf-8")  # fmt: skip
        try:
            if docker.run(docker.gateway_args(gw, ctx.product_id), timeout=120).returncode != 0:
                return [], "The Browser Use gateway couldn't start.", {}
            for src, dest in ((GATEWAY_SCRIPT, "/tmp/bu_gateway.py"), (gw_cfg, "/tmp/agnoguard-gw.json")):
                docker.run(["cp", str(src), f"{gw}:{dest}"], timeout=60)
        finally:
            gw_cfg.unlink(missing_ok=True)  # test-login values: only inside the gateway
        if docker.run(["start", gw], timeout=60).returncode != 0 or docker.run(["network", "connect", "--alias", "gw", net, gw], timeout=60).returncode != 0:
            return [], "The Browser Use gateway couldn't start.", {}
        if not _wait_ready(gw):
            return [], "The Browser Use gateway didn't start in time.", {}

        agent_cfg = work / "bu.json"
        agent_cfg.write_text(json.dumps({
            "startUrl": f"http://{target['host']}:{target['port']}", "journeys": [j.model_dump(by_alias=True) for j in journeys],
            "model": ai_settings.get_model(), "token": token, "maxSteps": max_steps, "journeySeconds": journey_seconds,
            "vision": settings.browser_use_vision, "allowWrites": allow_writes,
        }), encoding="utf-8")  # fmt: skip
        try:
            if docker.run(docker.agent_args(agent, ctx.product_id, net), timeout=120).returncode != 0:
                return [], "Browser Use couldn't start.", {}
            for src, dest in ((AGENT_SCRIPT, "/home/agent/bu_agent.py"), (agent_cfg, "/home/agent/agnoguard-bu.json")):
                docker.run(["cp", str(src), f"{agent}:{dest}"], timeout=60)
        finally:
            agent_cfg.unlink(missing_ok=True)
        session = BrowserSession([docker.cli() or "docker", "start", "--attach", agent], work / "browser-use.log", docker.env())
        deadline = time.monotonic() + total_s
        try:
            while time.monotonic() < deadline:
                event = session.receive(max(5.0, deadline - time.monotonic()), ctx.should_cancel)
                if event is None or event.get("type") == "done":
                    break
                if event.get("type") == "start" and isinstance(event.get("index"), int) and 1 <= event["index"] <= len(journeys):
                    ctx.progress(f"Browser Use journey {event['index']} of {len(journeys)}: {journeys[event['index'] - 1].name}")
                elif event.get("type") == "journey":
                    events.append(event)
        except Cancelled:
            session.kill()
            raise
        except TimeoutError:
            session.kill()
            note = "Browser Use didn't finish in time."
        finally:
            session.finish(timeout_s=30)
        gateway_log = _gateway_log(gw)
    except (docker.DockerError, OSError, subprocess.TimeoutExpired) as exc:
        return [], f"Browser Use couldn't run: {type(exc).__name__}", {}
    finally:
        grant = llm_proxy.revoke(token)
        for name in (agent, gw):
            try:
                docker.run(["rm", "--force", name], timeout=60)
            except (docker.DockerError, OSError, subprocess.TimeoutExpired):
                pass
        try:
            docker.run(["network", "rm", net], timeout=30)
        except (docker.DockerError, OSError, subprocess.TimeoutExpired):
            pass
    usage = {"modelCalls": grant.calls if grant else 0, "tokensIn": grant.tokens_in if grant else 0, "tokensOut": grant.tokens_out if grant else 0}
    (work / "out").mkdir(exist_ok=True)
    (work / "out" / "bu-gateway.json").write_text(json.dumps([_public_entry(e, clean) for e in gateway_log], indent=1), encoding="utf-8")
    records = [_record(i, j, next((e for e in events if e.get("index") == i), None), [e for e in gateway_log if e.get("j") == i], work / "out", clean) for i, j in enumerate(journeys, start=1)]
    return records, note, usage


def _hide(text: str, hidden: list[str]) -> str:
    for s in sorted(hidden, key=len, reverse=True):
        if s:
            text = text.replace(s, "[REDACTED]")
    return text


def _wait_ready(gw: str, timeout_s: float = 30) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if '"kind": "ready"' in docker.logs(gw, tail=20):
            return True
        time.sleep(0.5)
    return False


def _gateway_log(gw: str) -> list[dict[str, Any]]:
    out = docker.run(["logs", gw], timeout=60).stdout
    entries = []
    for line in out.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("kind") in ("web", "llm"):
            entries.append(e)
    return entries


def _public_entry(e: dict[str, Any], clean) -> dict[str, Any]:
    return {k: (clean(v) if isinstance(v, str) else v) for k, v in e.items()}


def _one_line(code: str) -> str:
    text = " ".join(line.strip() for line in code.splitlines() if line.strip() and not line.strip().startswith("#"))
    return text[:160] + ("…" if len(text) > 160 else "")


def _record(i: int, journey: Journey, event: dict[str, Any] | None, entries: list[dict[str, Any]], out: Path, clean) -> dict[str, Any]:
    """A journey in journeys' record shape, judged from the gateway log."""
    web = [e for e in entries if e.get("kind") == "web"]
    problems, blocked = [], []
    for e in web:
        url = clean(str(e.get("url", "")))
        if e.get("blocked"):
            blocked.append({"method": e.get("m"), "url": url, "why": e.get("why")})
        elif e.get("error"):
            problems.append({"severity": "medium", "code": "UI-REQ", "text": f"{e.get('m')} {url}: the app didn't answer ({e['error']})"})
        elif isinstance(e.get("s"), int) and e["s"] >= 500:
            problems.append({"severity": "high", "code": "UI-HTTP", "text": f"HTTP {e['s']}  {e.get('m')} {url}"})
    loaded = any(isinstance(e.get("s"), int) and e["s"] < 400 and e.get("m") == "GET" for e in web)
    needs_approval = any(b["why"] and "approval" in b["why"] for b in blocked)
    llm_failed = any(e.get("kind") == "llm" and (e.get("s") is None or e["s"] >= 400) for e in entries)

    record: dict[str, Any] = {
        "name": journey.name, "goal": journey.goal, "startPath": journey.start_path, "steps": [], "problems": problems,
        "blocked": blocked, "screenshots": [], "note": None, "engine": "browser-use",
    }  # fmt: skip
    if event is None:
        record["end"] = "ai" if llm_failed else "browser"
        return record
    record["steps"] = [{"n": n, "action": "code", "target": clean(_one_line(c)), "path": None, "note": None, "screenshot": None} for n, c in enumerate(event.get("cells") or [], start=1)]
    status, success = event.get("status"), event.get("success")
    text = clean(str(event.get("text") or ""))[:600]
    if status == "completed" and success is True:
        record["end"] = "done" if loaded else "stuck"
        if not loaded:
            record["note"] = "The agent reported success, but AgnoGuard saw no page of the app load."
    elif status == "completed":
        record["end"] = "needs-approval" if needs_approval else "stuck"
    elif status in ("max_steps", "timeout"):
        record["end"] = {"max_steps": "limit", "timeout": "time"}[status]
    else:
        record["end"] = "ai" if llm_failed or "model" in str(event.get("error") or "").lower() else "browser"
    if text and not record["note"]:
        record["note"] = f"The agent's own account (not used for the result): {text}"
    record["agent"] = {"status": status, "success": success, "steps": event.get("steps"), "usage": event.get("usage"), "error": clean(str(event.get("error") or ""))[:500] or None}
    shot = event.get("screenshot")
    if isinstance(shot, str):
        try:
            data = base64.b64decode(shot, validate=True)
        except ValueError:
            data = b""
        name = f"bu-j{i:02d}.jpg"
        if data.startswith(JPEG_MAGIC) and len(data) <= MAX_SHOT_BYTES:
            (out / name).write_bytes(data)
            record["screenshots"].append(name)
    return record
