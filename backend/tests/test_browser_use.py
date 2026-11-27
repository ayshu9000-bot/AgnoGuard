"""Browser Use for UI journeys: the agent runs in its own container behind AgnoGuard's gateway,
never holds the AI key, and can't change data without approval. Results come from the gateway's
request log, not from what the agent says. Tests never use the real AI key: a scripted model."""

import json
import re
import time
from types import SimpleNamespace as NS

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse

from app import llm_proxy
from app.sandbox import docker
from app.testing.adapters import ui_browser_use
from app.testing.adapters.ui_journeys import Journey, journey_results

from .conftest import _serve, make_zip, wait_ready, wait_run


# ── The model relay: the key stays in the backend ────────────────────────────
@pytest.fixture
def provider(monkeypatch):
    """A scripted provider that records what reaches it."""
    seen: list[dict] = []
    app = FastAPI()

    @app.post("/v1/chat/completions")
    async def chat(request: Request):
        seen.append({"auth": request.headers.get("authorization"), "body": await request.json()})
        return {"id": "x", "object": "chat.completion", "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}}

    server, url = _serve(app)
    monkeypatch.setattr(llm_proxy, "PROVIDER_URL", url + "/v1/chat/completions")
    from app import ai_settings

    monkeypatch.setattr(ai_settings, "get_api_key", lambda: "sk-test-not-real-0001")
    monkeypatch.setattr(ai_settings, "get_model", lambda: "owner/chosen-model")
    yield seen
    server.should_exit = True


def test_relay_checks_the_token_and_keeps_the_key(app_client, provider):
    c = app_client  # no session cookie: the run token is the only way in
    url = "/api/v1/llm-proxy/v1/chat/completions"
    body = {"model": "agent-picked-model", "messages": [{"role": "user", "content": "x"}], "max_tokens": 999999, "user": "x", "stream": False}
    assert c.post(url, json=body, headers={"X-AgnoGuard-Client": ""}).status_code == 401  # no token
    assert c.post(url, json=body, headers={"Authorization": "Bearer agr_made-up"}).status_code == 401

    token = llm_proxy.issue("run_000000000001", max_calls=2, ttl_s=60)
    ok = c.post(url, json=body, headers={"Authorization": f"Bearer {token}"})  # no X-AgnoGuard-Client needed
    assert ok.status_code == 200 and ok.json()["choices"][0]["message"]["content"] == "hi"
    sent = provider[-1]
    assert sent["auth"] == "Bearer sk-test-not-real-0001"  # the real key is added here, never given to the agent
    assert sent["body"]["model"] == "owner/chosen-model"  # never the agent's choice
    assert sent["body"]["max_tokens"] == llm_proxy.MAX_TOKENS and "user" not in sent["body"]
    assert c.post(url, json={**body, "stream": True}, headers={"Authorization": f"Bearer {token}"}).status_code == 400  # not counted
    assert c.post(url, json=body, headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert c.post(url, json=body, headers={"Authorization": f"Bearer {token}"}).status_code == 429  # call budget used up
    grant = llm_proxy.revoke(token)
    assert grant and grant.calls == 2 and grant.tokens_in == 14
    assert c.post(url, json=body, headers={"Authorization": f"Bearer {token}"}).status_code == 401  # revoked with the run


def test_relay_tokens_expire():
    token = llm_proxy.issue("run_000000000001", max_calls=5, ttl_s=-1)
    with pytest.raises(llm_proxy.ProxyError) as exc:
        llm_proxy.complete(token, {"messages": []})
    assert exc.value.status == 401
    llm_proxy.revoke(token)


# ── Containment ──────────────────────────────────────────────────────────────
def test_agent_and_gateway_containers_are_locked_down():
    agent = docker.agent_args("agnoguard-run-x-bu", "prd_x", "agnoguard-run-x-bunet")
    a = " ".join(agent)
    assert "--network agnoguard-run-x-bunet" in a  # the internal network: the gateway is all it reaches
    for flag in ("--user 10002:10002", "--cap-drop ALL", "--security-opt no-new-privileges", "--memory 2g", "--pids-limit 1024", "ANONYMIZED_TELEMETRY=false"):
        assert flag in a, flag
    assert "--publish" not in agent and "--mount" not in agent and "--privileged" not in agent
    assert not any("KEY" in x and "=" in x and "TELEMETRY" not in x and "LOGIN" not in x for x in agent)  # no AI key
    gw = " ".join(docker.gateway_args("agnoguard-run-x-gw", "prd_x"))
    for flag in ("--user 65534:65534", "--cap-drop ALL", "--security-opt no-new-privileges", "--memory 128m"):
        assert flag in gw, flag
    assert "@sha256:" in docker.PYTHON_BASE and docker.BROWSER_USE_VERSION in docker.BROWSER_USE_DOCKERFILE
    assert f"browser-use=={docker.BROWSER_USE_VERSION}" in docker.BROWSER_USE_DOCKERFILE  # pinned exactly


def test_only_plain_http_targets():
    assert ui_browser_use.supported("http://127.0.0.1:5000") is None
    assert "plain-HTTP" in ui_browser_use.supported("https://staging.example.com")


# ── Judging: the gateway's log decides, not the agent ────────────────────────
J = Journey(name="Buy", goal="Buy socks", startPath="/")


def _rec(event, entries, tmp_path):
    return ui_browser_use._record(1, J, event, entries, tmp_path, lambda t: t)


def test_agent_success_needs_a_page_seen_and_no_server_errors(tmp_path):
    done = {"status": "completed", "success": True, "text": "All good", "cells": ["new_tab('/')"]}
    ok = _rec(done, [{"kind": "web", "m": "GET", "url": "/", "s": 200}], tmp_path)
    assert ok["end"] == "done" and ok["problems"] == []
    r = journey_results([ok], {})[0]
    assert r.status == "passed" and "1. code new_tab('/')" in r.reproduction and "agent's own account" in r.description

    boom = _rec(done, [{"kind": "web", "m": "GET", "url": "/", "s": 200}, {"kind": "web", "m": "GET", "url": "/cart", "s": 500}], tmp_path)
    r = journey_results([boom], {})[0]
    assert (r.status, r.severity, r.code) == ("failed", "high", "UI-HTTP")  # the agent said "success"; the app said 500

    nothing = _rec(done, [], tmp_path)
    assert nothing["end"] == "stuck" and "saw no page" in nothing["note"]  # a claim with no evidence isn't a pass


def test_blocked_writes_and_agent_failures_are_never_passes(tmp_path):
    blocked = [{"kind": "web", "m": "GET", "url": "/", "s": 200}, {"kind": "web", "m": "POST", "url": "/order", "s": None, "blocked": "approval", "why": "Changes data: needs approval"}]
    r = _rec({"status": "completed", "success": False, "text": "needs approval"}, blocked, tmp_path)
    assert r["end"] == "needs-approval" and journey_results([r], {})[0].code == "UI-APPROVAL"
    assert _rec({"status": "max_steps", "success": None}, [], tmp_path)["end"] == "limit"
    assert _rec({"status": "timeout", "success": None}, [], tmp_path)["end"] == "time"
    assert _rec(None, [{"kind": "llm", "s": 429}], tmp_path)["end"] == "ai"
    assert _rec(None, [], tmp_path)["end"] == "browser"
    for rec in (_rec({"status": "max_steps"}, [], tmp_path), _rec(None, [], tmp_path)):
        assert journey_results([rec], {})[0].status != "passed"


def test_agent_screenshots_must_be_real_jpegs(tmp_path):
    import base64

    good = _rec({"status": "completed", "success": True, "screenshot": base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 100).decode()}, [], tmp_path)
    assert good["screenshots"] == ["bu-j01.jpg"] and (tmp_path / "bu-j01.jpg").read_bytes().startswith(b"\xff\xd8\xff")
    (tmp_path / "bu-j01.jpg").unlink()
    bad = _rec({"status": "completed", "success": True, "screenshot": base64.b64encode(b"<svg onload=alert(1)>").decode()}, [], tmp_path)
    assert bad["screenshots"] == [] and not (tmp_path / "bu-j01.jpg").exists()


# ── Real Docker: real Browser Use, real Chrome, real gateway; scripted model ──
SHOP_HITS: list[str] = []


def _shop() -> FastAPI:
    app = FastAPI()

    @app.get("/", response_class=HTMLResponse)
    def home():
        return "<html><head><title>Shop</title></head><body><h1>Shop</h1><a href='/about'>About</a></body></html>"

    @app.get("/about", response_class=HTMLResponse)
    def about():
        return "<html><body>About us</body></html>"

    @app.get("/broken")
    def broken():
        return PlainTextResponse("boom", status_code=500)

    @app.post("/order")
    def order():
        SHOP_HITS.append("POST /order")
        return PlainTextResponse("ordered", status_code=200)

    return app


def _scripted_model() -> FastAPI:
    """Plays Browser Use's model: one Python cell per journey, then finish. Picks the cell from the goal."""
    app = FastAPI()

    @app.post("/v1/chat/completions")
    async def chat(request: Request):
        body = await request.json()
        msgs = body["messages"]
        task = next(m["content"] for m in msgs if m["role"] == "user")
        task = task if isinstance(task, str) else json.dumps(task)
        start = re.search(r"Start at (\S+)\.\n", task).group(1).rstrip("/")
        goal = re.search(r"Goal: (.+)", task).group(1).lower()  # not the rules, which mention orders too
        done = any(m["role"] == "assistant" for m in msgs)
        if not done:
            if "about" in goal:
                code = f"new_tab('{start}/about')\nwait_for_load()\nprint(page_info())"
            elif "broken" in goal:
                code = f"new_tab('{start}/broken')\nwait_for_load()\nprint(page_info())"
            else:  # place an order: a data-changing request from the page
                code = f"new_tab('{start}/')\nwait_for_load()\nprint(js(\"return fetch('/order', {{method: 'POST', body: 'q=socks'}}).then(r => r.status)\"))"
            call = ("python", {"code": code})
        else:
            success = "order" not in goal
            call = ("finish", {"result": "Looks fine to me" if success else "Needs approval to order", "success": success})
        msg = {"role": "assistant", "content": None, "tool_calls": [{"id": f"c{len(msgs)}", "type": "function", "function": {"name": call[0], "arguments": json.dumps(call[1])}}]}
        return JSONResponse({"id": "x", "object": "chat.completion", "created": 0, "model": body["model"], "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls"}], "usage": {"prompt_tokens": 50, "completion_tokens": 10}})

    return app


@pytest.mark.docker
def test_real_browser_use_journeys(client, monkeypatch):
    docker.reset_status_cache()
    if not docker.status()[0]:
        pytest.skip("Docker is not available")
    from app import ai_settings
    from app.api import llm_proxy as relay_api
    from app.testing.adapters import ui_adapter

    shop, shop_url = _serve(_shop())
    model, model_url = _serve(_scripted_model())
    relay_app = FastAPI()
    relay_app.include_router(relay_api.router, prefix="/api/v1")  # the real relay route, on its own port
    relay, relay_url = _serve(relay_app)
    monkeypatch.setattr(llm_proxy, "PROVIDER_URL", model_url + "/v1/chat/completions")
    monkeypatch.setattr(ui_browser_use, "LLM_UPSTREAM_PORT", int(relay_url.rsplit(":", 1)[1]))
    monkeypatch.setattr(ai_settings, "get_api_key", lambda: "sk-test-not-real-0002")
    monkeypatch.setattr(ai_settings, "get_model", lambda: "scripted-model")
    monkeypatch.setattr(ui_adapter, "ASK", lambda s, p: (_ for _ in ()).throw(AssertionError("no planning: goals are given")))
    SHOP_HITS.clear()
    pid = client.post(
        "/api/v1/products/zip",
        files={"file": ("s.zip", make_zip({"s/index.html": "<html></html>"}), "application/zip")},
        data={"name": "bu-shop", "checks": "ui", "ownerEmail": "owner@example.com"},
    ).json()["id"]
    try:
        wait_ready(client, pid)
        assert client.put(f"/api/v1/products/{pid}/target", json={"url": shop_url, "environment": "staging", "authorized": True}).status_code == 200
        goals = ["Read the about page", "Open the broken page", "Place an order"]
        start = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "ui", "options": {"agent": "browser-use", "maxPages": 3, "goals": goals, "maxSteps": 4, "journeySeconds": 120}})
        assert start.status_code == 201, start.text
        run = wait_run(client, start.json()["id"], timeout=1500)
        assert run["status"] == "completed", (run["statusDetail"], run["error"], [(x["name"], x["description"], x["error"]) for x in run["results"]])
        by = {x["name"]: x for x in run["results"]}
        assert run["summary"]["aiAgent"] == "browser-use" and run["summary"]["modelCalls"] == 6, (
            run["summary"],
            client.get(f"/api/v1/test-runs/{run['id']}/artifacts/browser-use.log").text[:6000],
            [(e.get("j"), e.get("kind"), e.get("m"), e.get("url"), e.get("s"), e.get("blocked")) for e in client.get(f"/api/v1/test-runs/{run['id']}/artifacts/ui-gateway.json").json()],
        )
        about, broken, order = by["Journey: Read the about page"], by["Journey: Open the broken page"], by["Journey: Place an order"]
        assert about["status"] == "passed", about
        assert (broken["status"], broken["severity"], broken["code"]) == ("failed", "high", "UI-HTTP"), broken  # despite the agent's "fine"
        assert (order["status"], order["code"]) == ("inconclusive", "UI-APPROVAL"), order
        assert SHOP_HITS == []  # the POST never reached the app
        assert "new_tab" in about["reproduction"] and about["screenshot"]
        img = client.get(f"/api/v1/test-runs/{run['id']}/artifacts/{about['screenshot']}")
        assert img.status_code == 200 and img.content[:3] == b"\xff\xd8\xff" and img.headers["content-type"] == "image/jpeg"
        gw_log = client.get(f"/api/v1/test-runs/{run['id']}/artifacts/ui-gateway.json").json()
        assert any(e.get("blocked") == "approval" and e["m"] == "POST" for e in gw_log)
        assert not llm_proxy._grants  # the run token was revoked
        assert not [c for c in docker.run(["ps", "-a", "--format", "{{.Names}}"]).stdout.split() if run["id"].replace("_", "-") in c]
    finally:
        client.delete(f"/api/v1/products/{pid}")
        for s in (shop, model, relay):
            s.should_exit = True
