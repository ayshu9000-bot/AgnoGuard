"""AI explanations of sandbox failures (the AI call itself is faked)."""

import json
import time

import pytest
from pydantic import SecretStr

from app import explain
from app.config import settings

from .conftest import make_zip, wait_ready
from .test_sandbox import _register, _wait_sandbox, fake_docker  # noqa: F401  (fixture)

REPLY = {
    "title": "pip can't install a package from Git",
    "cause": "requirements.txt installs django-import-export from a Git URL, and the build image has no git.",
    "evidence": "ERROR: Cannot find command 'git' - do you have 'git' installed and in your PATH?",
    "fix": ["Pin django-import-export to a released version in requirements.txt"],
    "owner": "both",
}


@pytest.fixture
def ai(monkeypatch):
    calls: list[str] = []

    def fake(prompt: str):
        calls.append(prompt)
        return "Here you go:\n```json\n" + json.dumps(REPLY) + "\n```", "test-model"

    monkeypatch.setattr(settings, "ai_api_key", SecretStr("sk-or-v1-test-key-0000"))
    monkeypatch.setattr(explain, "ask_model", fake)
    return calls


def _fail_build(fake_docker, monkeypatch):  # noqa: F811
    from app.sandbox import service as sandbox
    from app.testing.adapters.base import ProcessResult

    def failing_build(cmd, cwd, log_path, timeout_s, should_cancel, env=None):
        log_path.write_text("#7 RUN pip install -r requirements.txt\nAuthorization: Bearer abcdefghijklmnopqrstu\n"
                            "ERROR: Cannot find command 'git' - do you have 'git' installed and in your PATH?\n", encoding="utf-8")  # fmt: skip
        return ProcessResult(1, False, False, 0.1)

    monkeypatch.setattr(sandbox, "run_process", failing_build)


def _wait_explained(client, pid, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        e = client.get(f"/api/v1/products/{pid}").json()["sandbox"]["explanation"]
        if e and e["status"] != "pending":
            return e
        time.sleep(0.2)
    raise AssertionError("no explanation")


def test_no_explanation_without_asking_by_default(client, fake_docker, monkeypatch):  # noqa: F811
    """Automatic explanations are off: a failed build makes no AI call until the owner clicks Explain."""
    _fail_build(fake_docker, monkeypatch)
    calls = []
    monkeypatch.setattr(settings, "ai_api_key", SecretStr("sk-or-v1-test-key-0000"))
    monkeypatch.setattr(explain, "ask_model", lambda prompt: calls.append(prompt) or ("{}", "m"))
    pid = _register(client)
    wait_ready(client, pid)
    assert _wait_sandbox(client, pid)["sandbox"]["status"] == "failed"
    assert calls == []
    assert client.get(f"/api/v1/products/{pid}").json()["sandbox"]["explanation"] is None


def test_build_failure_is_explained_for_the_owner(client, fake_docker, monkeypatch, ai):  # noqa: F811
    _fail_build(fake_docker, monkeypatch)
    monkeypatch.setattr(settings, "ai_explain_failures", True)  # the automatic path (off by default)
    pid = _register(client)
    wait_ready(client, pid)
    assert _wait_sandbox(client, pid)["sandbox"]["status"] == "failed"
    e = _wait_explained(client, pid)
    assert e["status"] == "done" and e["model"] == "test-model"
    assert e["content"] == REPLY
    nxt = client.get(f"/api/v1/products/{pid}").json()["assessment"]["next"]
    assert nxt == {"message": f"The app couldn't be built: {REPLY['title']}. See the AI explanation on the Sandbox card.", "tone": "danger"}
    # The model saw the log line and facts about the app, but never the secret.
    prompt = ai[0]
    assert "Cannot find command 'git'" in prompt and '"frameworks"' in prompt and "FROM python" in prompt
    assert "abcdefghijklmnopqrstu" not in prompt

    # Same failure, same input: no second AI call. "Explain again" forces one.
    from app.db import SessionLocal
    from app.models import Product

    with SessionLocal() as db:
        again = explain.request(db, db.get(Product, pid), "local-admin")
        assert again is not None and again.status == "done"
    assert len(ai) == 1
    assert client.post(f"/api/v1/products/{pid}/sandbox/explain").status_code == 200
    _wait_explained(client, pid)
    assert len(ai) == 2
    client.delete(f"/api/v1/products/{pid}")


def test_no_key_still_explains_with_the_built_in_rules(client, fake_docker, monkeypatch):  # noqa: F811
    _fail_build(fake_docker, monkeypatch)
    monkeypatch.setattr(settings, "ai_api_key", None)
    pid = _register(client)
    wait_ready(client, pid)
    product = _wait_sandbox(client, pid)
    assert product["sandbox"]["status"] == "failed" and product["sandbox"]["explanation"] is None  # nothing until asked
    assert client.post(f"/api/v1/products/{pid}/sandbox/explain").status_code == 200
    e = _wait_explained(client, pid)
    assert e["status"] == "done" and e["model"] == "Built-in rules" and e["content"]["title"]
    assert "No AI key" in e["error"]  # why the AI wasn't used
    client.delete(f"/api/v1/products/{pid}")


def test_bad_ai_reply_falls_back_to_the_rules_not_a_crash(client, fake_docker, monkeypatch):  # noqa: F811
    _fail_build(fake_docker, monkeypatch)
    monkeypatch.setattr(settings, "ai_explain_failures", True)  # the automatic path (off by default)
    monkeypatch.setattr(settings, "ai_api_key", SecretStr("sk-or-v1-test-key-0000"))
    monkeypatch.setattr(explain, "ask_model", lambda prompt: ("I think it's broken.", "m"))
    pid = _register(client)
    wait_ready(client, pid)
    _wait_sandbox(client, pid)
    e = _wait_explained(client, pid)
    assert e["status"] == "done" and e["model"] == "Built-in rules" and "JSON" in e["error"]
    assert client.get(f"/api/v1/products/{pid}").json()["sandbox"]["status"] == "failed"  # status untouched
    client.delete(f"/api/v1/products/{pid}")


NPM_ERESOLVE = """#9 3.105 npm error code ERESOLVE
#9 3.106 npm error ERESOLVE unable to resolve dependency tree
#9 3.211 npm error For a full report see:
ERROR: failed to build: failed to solve: process "/bin/sh -c npm install --no-audit --no-fund" did not complete successfully: exit code: 1"""


def test_rules_read_the_npm_peer_dependency_failure():
    c = explain.explain_from_rules(NPM_ERESOLVE)
    assert c.title == "npm can't resolve package versions" and c.owner == "repo"
    assert c.evidence == "#9 3.105 npm error code ERESOLVE"  # a real line from the log, never invented
    assert any("legacy-peer-deps" in step for step in c.fix)


def test_rules_never_invent_a_cause_for_an_unknown_failure():
    c = explain.explain_from_rules("step 1\nsomething odd\nERROR: the thing failed\nmore")
    assert c.title == "The build stopped with an error" and c.evidence == "ERROR: the thing failed"


def test_ollama_no_credit_says_where_to_add_it(monkeypatch):
    import httpx

    monkeypatch.setattr(settings, "ai_api_key", SecretStr("0123456789abcdef0123456789abcdef.abcdefghijklmnopqrstuvwx"))
    monkeypatch.setattr(settings, "ai_provider", "ollama")
    monkeypatch.setattr(settings, "ollama_base_url", "https://ollama.com")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(402, text="{}"))
    with pytest.raises(RuntimeError, match="ollama.com/plans"):
        explain.ask_model("x")


@pytest.mark.parametrize(
    ("status", "message"),
    [(404, "isn't available. Change AGNOGUARD_AI_MODEL"), (401, "key was refused"), (402, "No credit"), (500, "returned 500")],
)
def test_openrouter_errors_say_what_to_change(monkeypatch, status, message):
    import httpx

    monkeypatch.setattr(settings, "ai_api_key", SecretStr("sk-or-v1-test-key-0000"))
    monkeypatch.setattr(settings, "ai_provider", "openrouter")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(status, text="{}"))
    with pytest.raises(RuntimeError, match=message):
        explain.ask_model("x")


def test_test_key_also_checks_the_model(client, monkeypatch):
    from app import ai_settings

    async def ok_key(api_key):
        return True, "OpenRouter key is valid"

    async def no_model(provider, api_key, model):
        return False

    monkeypatch.setattr(settings, "ai_api_key", SecretStr("sk-or-v1-test-key-0000"))
    monkeypatch.setattr(settings, "ai_provider", "openrouter")
    monkeypatch.setattr(settings, "ai_model", "anthropic/claude-3.5-sonnet")
    monkeypatch.setattr(ai_settings, "verify_openrouter_key", ok_key)
    monkeypatch.setattr(ai_settings, "model_exists", no_model)
    r = client.post("/api/v1/settings/ai/test").json()
    assert r["ok"] is False and "model 'anthropic/claude-3.5-sonnet' isn't available" in r["message"]


def test_not_failed_nothing_to_explain(client):
    pid = client.post(
        "/api/v1/products/zip",
        files={"file": ("a.zip", make_zip({"a/main.py": "print(1)"}), "application/zip")},
        data={"name": "x", "checks": "api", "ownerEmail": "o@e.co"},
    ).json()["id"]
    wait_ready(client, pid)
    assert client.post(f"/api/v1/products/{pid}/sandbox/explain").status_code == 409
    client.delete(f"/api/v1/products/{pid}")

