"""The model relay for browser agents sends the key to the configured provider's own address, with the same
headers the assistant uses, and never to a guessed address.

Regression: with AGNOGUARD_AI_PROVIDER=google the relay used OpenRouter's address, which answered
401 "Missing Authentication header", so every AI journey ran zero steps."""

import httpx
import pytest
from pydantic import SecretStr

from app import ai_client, ai_settings, llm_proxy
from app.config import settings

KEY = "test-key-0123456789abcdef"
OK = {"model": "m", "choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
HOSTS = {
    "openrouter": "openrouter.ai",
    "google": "generativelanguage.googleapis.com",
    "openai": "api.openai.com",
    "anthropic": "api.anthropic.com",
    "ollama": "ollama.com",
}


@pytest.fixture
def sent(monkeypatch):
    calls: list[dict] = []

    def post(url, **kw):
        calls.append({"url": url, **kw})
        return httpx.Response(200, json=OK, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(llm_proxy, "PROVIDER_URL", None)
    return calls


def _configure(monkeypatch, provider, base_url=""):
    monkeypatch.setattr(settings, "ai_provider", provider)
    monkeypatch.setattr(settings, "ai_model", "")
    monkeypatch.setattr(settings, "ai_api_key", SecretStr(KEY))
    monkeypatch.setattr(settings, "ai_base_url", base_url)
    monkeypatch.setattr(settings, "ollama_base_url", "https://ollama.com")


def _relay():
    token = llm_proxy.issue("run_route", max_calls=3, ttl_s=30)
    return llm_proxy.complete(token, {"messages": [{"role": "user", "content": "hi"}], "model": "something-the-agent-chose"})


def test_every_configured_provider_has_a_known_address():
    assert {p["id"] for p in ai_settings.PROVIDERS} == set(HOSTS)  # a new provider must be added to this test too


@pytest.mark.parametrize("provider", sorted(HOSTS))
def test_the_relay_uses_each_providers_own_address_and_bearer_key(monkeypatch, sent, provider):
    _configure(monkeypatch, provider)
    status, _ = _relay()
    assert status == 200 and len(sent) == 1
    call = sent[0]
    assert HOSTS[provider] in call["url"] and call["url"].startswith("https://")
    assert call["headers"]["Authorization"] == f"Bearer {KEY}"
    assert call["headers"]["Content-Type"] == "application/json"
    assert call["json"]["model"] == ai_settings.get_model()  # never the agent's choice
    assert call["json"]["stream"] is False


def test_google_never_goes_to_openrouter(monkeypatch, sent):
    _configure(monkeypatch, "google")
    _relay()
    assert sent[0]["url"] == ai_settings.GOOGLE_OPENAI_URL
    assert "openrouter" not in sent[0]["url"] and "X-Title" not in sent[0]["headers"]


def test_openrouter_keeps_its_title_header(monkeypatch, sent):
    _configure(monkeypatch, "openrouter")
    _relay()
    assert sent[0]["headers"]["X-Title"] == "AgnoGuard"


@pytest.mark.parametrize("provider", sorted(HOSTS))
def test_the_relay_and_the_assistant_send_to_the_same_place(monkeypatch, sent, provider):
    if provider == "anthropic":
        pytest.skip("the assistant uses Anthropic's own SDK, not the OpenAI-compatible endpoint")
    _configure(monkeypatch, provider)
    _relay()
    ai_client.chat("system", "hello")
    relay_call, assistant_call = sent
    assert relay_call["url"] == assistant_call["url"]
    assert relay_call["headers"]["Authorization"] == assistant_call["headers"]["Authorization"]


@pytest.mark.parametrize("provider", ["gemini-flash", "gemini"])
def test_gemini_names_use_googles_address(monkeypatch, sent, provider):
    _configure(monkeypatch, provider)
    _relay()
    assert sent[0]["url"] == ai_settings.GOOGLE_OPENAI_URL


@pytest.mark.parametrize("provider", ["", "mistral", "deepseek", "GOOGLEE"])
def test_an_unsupported_provider_is_refused_and_the_key_goes_nowhere(monkeypatch, sent, provider):
    _configure(monkeypatch, provider)
    if provider == "":
        pytest.skip("an empty provider means the default (openrouter) in the settings")
    with pytest.raises(llm_proxy.ProxyError) as e:
        _relay()
    assert e.value.status == 503 and "not supported" in str(e.value)
    assert sent == []  # not one request, so the key was not sent anywhere
    with pytest.raises(ai_settings.UnsupportedProvider):
        ai_settings.chat_url(provider)


def test_the_error_names_the_providers_that_work():
    with pytest.raises(ai_settings.UnsupportedProvider) as e:
        ai_settings.chat_url("mistral")
    for name in ("openrouter", "google", "openai", "anthropic", "ollama"):
        assert name in str(e.value)


def test_a_custom_address_is_used_for_the_relay_too_but_only_over_https(monkeypatch, sent):
    _configure(monkeypatch, "openai", base_url="https://llm.example.com/v1/chat/completions")
    _relay()
    assert sent[0]["url"] == "https://llm.example.com/v1/chat/completions"
    sent.clear()
    _configure(monkeypatch, "openai", base_url="http://llm.example.com/v1/chat/completions")
    with pytest.raises(llm_proxy.ProxyError) as e:
        _relay()
    assert e.value.status == 503 and "https" in str(e.value)
    assert sent == []
    _configure(monkeypatch, "openai", base_url="http://localhost:11434/v1/chat/completions")  # a server on this PC needs no key over the internet
    _relay()
    assert sent[0]["url"].startswith("http://localhost:")


def test_no_key_no_call(monkeypatch, sent):
    _configure(monkeypatch, "google")
    monkeypatch.setattr(settings, "ai_api_key", SecretStr(""))
    with pytest.raises(llm_proxy.ProxyError) as e:
        _relay()
    assert e.value.status == 503 and sent == []


def test_a_provider_error_never_echoes_the_key(monkeypatch):
    _configure(monkeypatch, "google")
    leak = {"error": {"message": f"bad key {KEY}", "code": 401}}
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(401, json=leak, request=httpx.Request("POST", url)))
    status, data = _relay()
    assert status == 401 and KEY not in str(data) and "[REDACTED]" in data["error"]["message"]
