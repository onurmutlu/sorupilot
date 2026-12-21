import asyncio
import json

import httpx
import pytest

from app.config import ConfigError, Settings
from app.llm import (AnthropicLLM, CerebrasLLM, EchoLLM, FallbackLLM, GroqLLM, LLMError, OpenAILLM,
                     make_llm)

BASE = dict(bot_token="1:x", webhook_secret="s" * 32, webapp_url="https://x.test", encryption_key="k")
REPLY = json.dumps({"answer": "Merhaba, 42 numara uygundur.", "confident": True, "note": ""}, ensure_ascii=False)


def run(coro):
    return asyncio.run(coro)


def mock_client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def ok(request):
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": REPLY}}]})


def test_groq_request_shape():
    seen = []

    def handler(request):
        seen.append(request)
        return ok(request)

    llm = GroqLLM("gsk_test", "openai/gpt-oss-120b", client=mock_client(handler))
    out = run(llm("SİSTEM", [{"role": "user", "content": "SORU"}]))
    assert out == REPLY
    req = seen[0]
    assert str(req.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer gsk_test"
    body = json.loads(req.content)
    assert body["model"] == "openai/gpt-oss-120b"
    assert body["messages"] == [{"role": "system", "content": "SİSTEM"}, {"role": "user", "content": "SORU"}]
    assert body["max_completion_tokens"] == 1500
    assert body["reasoning_effort"] == "low" and body["include_reasoning"] is False


def test_cerebras_request_shape():
    seen = []

    def handler(request):
        seen.append(request)
        return ok(request)

    llm = CerebrasLLM("csk_test", "gpt-oss-120b", client=mock_client(handler))
    assert run(llm("S", [{"role": "user", "content": "Q"}])) == REPLY
    assert str(seen[0].url) == "https://api.cerebras.ai/v1/chat/completions"
    body = json.loads(seen[0].content)
    assert body["model"] == "gpt-oss-120b" and body["reasoning_effort"] == "low"


@pytest.mark.parametrize("status,retryable", [(429, True), (498, True), (503, True), (401, False), (400, False)])
def test_errors_marked_retryable(status, retryable):
    llm = GroqLLM("k", "m", client=mock_client(lambda r: httpx.Response(status, json={"error": {}})))
    with pytest.raises(LLMError) as info:
        run(llm("S", [{"role": "user", "content": "Q"}]))
    assert info.value.retryable is retryable
    assert "groq" in str(info.value)


def test_network_error_is_retryable():
    def handler(request):
        raise httpx.ConnectError("down")

    llm = GroqLLM("k", "m", client=mock_client(handler))
    with pytest.raises(LLMError) as info:
        run(llm("S", [{"role": "user", "content": "Q"}]))
    assert info.value.retryable


def test_fallback_on_rate_limit():
    calls = []

    def groq(request):
        calls.append("groq")
        return httpx.Response(429, json={"error": {"message": "rate limit"}})

    def cerebras(request):
        calls.append("cerebras")
        return ok(request)

    llm = FallbackLLM(GroqLLM("g", "m", client=mock_client(groq)), CerebrasLLM("c", "m", client=mock_client(cerebras)))
    assert run(llm("S", [{"role": "user", "content": "Q"}])) == REPLY
    assert calls == ["groq", "cerebras"]


def test_no_fallback_on_bad_key():
    calls = []

    def groq(request):
        calls.append("groq")
        return httpx.Response(401, json={"error": {}})

    def cerebras(request):
        calls.append("cerebras")
        return ok(request)

    llm = FallbackLLM(GroqLLM("g", "m", client=mock_client(groq)), CerebrasLLM("c", "m", client=mock_client(cerebras)))
    with pytest.raises(LLMError):
        run(llm("S", [{"role": "user", "content": "Q"}]))
    assert calls == ["groq"]


def test_groq_answer_parses_like_before():
    from app import assistant
    llm = GroqLLM("k", "m", client=mock_client(ok))
    draft = assistant.parse(run(llm("S", [{"role": "user", "content": "Q"}])))
    assert draft.answer == "Merhaba, 42 numara uygundur." and draft.confident


def test_make_llm_picks_provider():
    groq_only = make_llm(Settings(**BASE, groq_api_key="g"))
    assert isinstance(groq_only, GroqLLM) and groq_only.model == "openai/gpt-oss-120b"
    both = make_llm(Settings(**BASE, groq_api_key="g", cerebras_api_key="c"))
    assert isinstance(both, FallbackLLM) and isinstance(both.backup, CerebrasLLM)
    assert both.backup.model == "gpt-oss-120b"
    assert isinstance(make_llm(Settings(**BASE, llm_provider="cerebras", cerebras_api_key="c")), CerebrasLLM)
    assert isinstance(make_llm(Settings(**BASE, llm_provider="anthropic", llm_api_key="a")), AnthropicLLM)
    assert isinstance(make_llm(Settings(**BASE, llm_provider="openai", llm_api_key="o")), OpenAILLM)
    assert isinstance(make_llm(Settings(**BASE, llm_provider="echo")), EchoLLM)


@pytest.fixture
def env(monkeypatch):
    for key in ("LLM_PROVIDER", "LLM_API_KEY", "LLM_MODEL", "GROQ_API_KEY", "GROQ_MODEL",
                "CEREBRAS_API_KEY", "CEREBRAS_MODEL", "TELEGRAM_MODE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("BOT_TOKEN", "1:x")
    monkeypatch.setenv("WEBHOOK_SECRET", "s" * 32)
    monkeypatch.setenv("WEBAPP_URL", "https://x.test")
    monkeypatch.setenv("ENCRYPTION_KEY", "k")
    return monkeypatch


def test_env_defaults_to_groq(env):
    env.setenv("GROQ_API_KEY", "g")
    env.setenv("LLM_MODEL", "claude-haiku-5-5")   # an old value left on the server must not reach Groq
    s = Settings.from_env()
    assert s.llm_provider == "groq" and s.groq_api_key == "g"
    assert s.groq_model == "openai/gpt-oss-120b" and s.cerebras_api_key == ""


def test_env_groq_needs_key(env):
    with pytest.raises(ConfigError, match="GROQ_API_KEY"):
        Settings.from_env()


def test_env_anthropic_still_works(env):
    env.setenv("LLM_PROVIDER", "anthropic")
    env.setenv("LLM_API_KEY", "a")
    s = Settings.from_env()
    assert s.llm_provider == "anthropic" and s.llm_model == "claude-haiku-5-5"


def test_env_unknown_provider(env):
    env.setenv("LLM_PROVIDER", "gemini")
    with pytest.raises(ConfigError, match="LLM_PROVIDER"):
        Settings.from_env()


def test_groq_usage_is_metered():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": REPLY}}],
                                         "usage": {"prompt_tokens": 900, "completion_tokens": 120}})

    out = run(GroqLLM("k", "openai/gpt-oss-120b", client=mock_client(handler))("S", [{"role": "user", "content": "Q"}]))
    assert out.provider == "groq" and out.model == "openai/gpt-oss-120b"
    assert (out.input_tokens, out.output_tokens) == (900, 120)
