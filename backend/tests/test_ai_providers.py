"""Ollama Cloud as a provider: every model path uses it, and the key only goes over https."""

import httpx
import pytest
from pydantic import SecretStr

from app import ai_client, ai_settings, llm_proxy
from app.agent_platform.models.base import ChatMessage
from app.agent_platform.models.factory import ModelProviderFactory
from app.agent_platform.models.openrouter_provider import OllamaCloudProvider
from app.config import settings
from app.intelligence.model_registry import get_model_provider

KEY = "0123456789abcdef0123456789abcdef.abcdefghijklmnopqrstuvwx"
OK = {"model": "gpt-oss:120b", "choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 1}}


@pytest.fixture
def ollama(monkeypatch):
    monkeypatch.setattr(settings, "ai_provider", "ollama")
    monkeypatch.setattr(settings, "ai_model", "gpt-oss:120b")
    monkeypatch.setattr(settings, "ai_api_key", SecretStr(KEY))
    monkeypatch.setattr(settings, "ollama_base_url", "https://ollama.com")


@pytest.fixture
def sent(monkeypatch):
    """Records every request instead of sending it."""
    calls: list[dict] = []

    def post(url, **kw):
        calls.append({"url": url, **kw})
        return httpx.Response(200, json=OK, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(httpx.Client, "post", lambda self, url, **kw: post(url, **kw))
    return calls


@pytest.mark.parametrize("url", ["http://ollama.com", "http://203.0.113.5:11434", "ftp://ollama.com", "https://user:pw@ollama.com", "ollama.com", ""])
def test_only_https_or_this_pc_is_allowed(monkeypatch, url):
    monkeypatch.setattr(settings, "ollama_base_url", url)
    with pytest.raises(RuntimeError, match="https"):
        ai_settings.ollama_base()


@pytest.mark.parametrize("url", ["https://ollama.com", "https://ollama.com/", "http://localhost:11434", "http://127.0.0.1:11434"])
def test_allowed_addresses(monkeypatch, url):
    monkeypatch.setattr(settings, "ollama_base_url", url)
    assert ai_settings.ollama_base() == url.rstrip("/")


def test_explainer_planner_path_sends_the_key_to_ollama_only(ollama, sent):
    text, model = ai_client.chat("sys", "hi")
    assert (text, model) == ("ok", "gpt-oss:120b")
    assert sent[0]["url"] == "https://ollama.com/v1/chat/completions"
    assert sent[0]["headers"]["Authorization"] == f"Bearer {KEY}"
    assert "X-Title" not in sent[0]["headers"]  # that header is OpenRouter's


def test_agent_runtime_path(ollama, sent):
    provider = ModelProviderFactory.get_provider()
    assert isinstance(provider, OllamaCloudProvider)
    r = provider.generate("gpt-oss:120b", [ChatMessage("user", "hi")])
    assert (r.provider, r.content, r.total_cost_usd) == ("ollama", "ok", 0.0)
    assert sent[0]["url"].startswith("https://ollama.com/")


def test_agent_can_choose_ollama_itself(monkeypatch, sent):
    monkeypatch.setattr(settings, "ai_provider", "openrouter")
    monkeypatch.setattr(settings, "ollama_base_url", "https://ollama.com")
    assert isinstance(ModelProviderFactory.get_provider(provider_name="ollama", api_key=KEY), OllamaCloudProvider)


def test_reasoning_agents_path_is_labelled_ollama_not_mock(ollama, sent):
    provider = get_model_provider()
    text, meta = provider.complete("hi", system="sys")
    assert (text, meta.provider, meta.is_mock) == ("ok", "ollama", False)
    assert sent[0]["url"] == "https://ollama.com/v1/chat/completions"


def test_browser_relay_path(ollama, sent):
    token = llm_proxy.issue("run_x", max_calls=1, ttl_s=30)
    status, data = llm_proxy.complete(token, {"messages": [{"role": "user", "content": "hi"}]})
    assert status == 200 and data["choices"][0]["message"]["content"] == "ok"
    assert sent[0]["url"] == "https://ollama.com/v1/chat/completions"
    assert sent[0]["json"]["model"] == "gpt-oss:120b"  # the agent never picks the model


def test_unsafe_address_sends_nothing_on_any_path(ollama, sent, monkeypatch):
    monkeypatch.setattr(settings, "ollama_base_url", "http://ollama.example.com")
    with pytest.raises(RuntimeError, match="https"):
        ai_client.chat("sys", "hi")
    with pytest.raises(RuntimeError, match="https"):
        ModelProviderFactory.get_provider()
    with pytest.raises(RuntimeError, match="https"):
        get_model_provider()
    token = llm_proxy.issue("run_y", max_calls=1, ttl_s=30)
    with pytest.raises(llm_proxy.ProxyError) as e:
        llm_proxy.complete(token, {"messages": []})
    assert e.value.status == 503
    assert sent == []  # not one request left this PC


def test_provider_errors_never_echo_the_key(ollama, monkeypatch):
    def boom(url, **kw):
        raise httpx.ConnectError(f"cannot reach {url} with {kw['headers']['Authorization']}")

    monkeypatch.setattr(httpx, "post", boom)
    with pytest.raises(RuntimeError) as e:
        ai_client.chat("sys", "hi")
    assert KEY not in str(e.value)
    with pytest.raises(RuntimeError) as e2:
        get_model_provider().complete("hi")
    assert KEY not in str(e2.value)
