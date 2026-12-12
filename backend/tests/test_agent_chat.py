"""POST /agents/{id}/chat: proves an agent reaches its model, with its own prompt, and reports failures plainly."""

from app import ai_settings
from app.agent_platform.models import factory
from app.agent_platform.models.base import ModelResponse
from app.agent_platform.models.exceptions import AuthenticationError

from .conftest import signed_in


class FakeProvider:
    provider_name = "fake"

    def __init__(self, fail: Exception | None = None):
        self.fail = fail
        self.seen: list = []

    def generate(self, model, messages, temperature=0.0, max_tokens=2048, timeout_s=60.0, tools=None):
        self.seen = messages
        if self.fail:
            raise self.fail
        return ModelResponse(content="pong", model=model, provider="fake", prompt_tokens=5, completion_tokens=1)


def _use(monkeypatch, provider, key="sk-test"):
    monkeypatch.setattr(ai_settings, "get_api_key", lambda: key)
    monkeypatch.setattr(factory.ModelProviderFactory, "get_provider", staticmethod(lambda name=None, api_key=None: provider))


def test_chat_returns_the_models_reply_with_the_agents_prompt(client, monkeypatch):
    fake = FakeProvider()
    _use(monkeypatch, fake)
    res = client.post("/api/v1/agents/qa-lead/chat", json={"message": "ping", "history": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]})
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True and body["reply"] == "pong" and body["model"]
    assert [m.role for m in fake.seen] == ["system", "user", "assistant", "user"]
    assert fake.seen[0].content and fake.seen[-1].content == "ping"


def test_a_provider_error_is_reported_not_raised(client, monkeypatch):
    _use(monkeypatch, FakeProvider(fail=AuthenticationError("key refused")))
    body = client.post("/api/v1/agents/qa-lead/chat", json={"message": "ping"}).json()
    assert body["ok"] is False and "AuthenticationError" in body["error"] and body["reply"] is None


def test_no_key_says_where_to_put_it(client, monkeypatch):
    _use(monkeypatch, FakeProvider(), key=None)
    body = client.post("/api/v1/agents/qa-lead/chat", json={"message": "ping"}).json()
    assert body["ok"] is False and "backend/.env" in body["error"]


def test_fixed_rule_planned_and_unknown_agents_are_refused(client, monkeypatch, planned_agent):
    _use(monkeypatch, FakeProvider())
    assert client.post("/api/v1/agents/policy-engine/chat", json={"message": "x"}).status_code == 409
    assert client.post(f"/api/v1/agents/{planned_agent}/chat", json={"message": "x"}).status_code == 409
    assert client.post("/api/v1/agents/nope/chat", json={"message": "x"}).status_code == 404
    assert client.post("/api/v1/agents/qa-lead/chat", json={"message": ""}).status_code == 422


def test_viewers_cannot_chat(client, monkeypatch):
    _use(monkeypatch, FakeProvider())
    assert signed_in(client, "viewer").post("/api/v1/agents/qa-lead/chat", json={"message": "x"}).status_code == 403


def test_every_agent_says_which_platform_it_is_for(client):
    data = client.get("/api/v1/agents").json()
    assert {p["id"] for p in data["platforms"]} == {"web", "mobile"}
    by_id = {a["id"]: a for a in data["items"]}
    assert by_id["mobile-ui"]["platforms"] == ["mobile"]
    assert by_id["ui-journeys"]["platforms"] == ["web"]
    assert all(a["platforms"] for a in data["items"])
