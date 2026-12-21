"""Language-model providers behind one call: `await llm(system, messages) -> str`.

`messages` alternate between {"role": "user"} and {"role": "assistant"}, starting with user.
"""
from __future__ import annotations

import json
import logging

import httpx

log = logging.getLogger("sorupilot.llm")


class MeteredText(str):
    def __new__(cls, text, provider, model, usage, input_key, output_key):
        obj = super().__new__(cls, text)
        obj.provider, obj.model = provider, model
        def count(key):
            value = usage.get(key)
            return value if type(value) is int and value >= 0 else None
        obj.input_tokens, obj.output_tokens = count(input_key), count(output_key)
        return obj


class LLMError(Exception):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class AnthropicLLM:
    def __init__(self, api_key: str, model: str, client: httpx.AsyncClient | None = None):
        self.api_key, self.model = api_key, model
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(45.0))

    async def __call__(self, system: str, messages: list[dict]) -> str:
        try:
            response = await self.client.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
                json={"model": self.model, "max_tokens": 600, "system": system, "messages": messages},
            )
        except httpx.HTTPError as exc:
            raise LLMError(f"anthropic {type(exc).__name__}", retryable=True) from None
        if response.status_code != 200:
            retryable = response.status_code in (429, 529) or response.status_code >= 500
            raise LLMError(f"anthropic {response.status_code}", retryable=retryable)
        data = response.json()
        return MeteredText("".join(part.get("text", "") for part in data.get("content", []) if part.get("type") == "text"), "anthropic", self.model, data.get("usage") or {}, "input_tokens", "output_tokens")

    async def close(self):
        await self.client.aclose()


class OpenAICompatibleLLM:
    """Any OpenAI-style /chat/completions endpoint (OpenAI, Groq, Cerebras)."""

    name = "openai"
    url = "https://api.openai.com/v1/chat/completions"
    max_tokens = 600
    extra: dict = {}

    def __init__(self, api_key: str, model: str, client: httpx.AsyncClient | None = None):
        self.api_key, self.model = api_key, model
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(45.0))

    async def __call__(self, system: str, messages: list[dict]) -> str:
        try:
            response = await self.client.post(
                self.url,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "max_completion_tokens": self.max_tokens, **self.extra,
                      "messages": [{"role": "system", "content": system}, *messages]},
            )
        except httpx.HTTPError as exc:
            raise LLMError(f"{self.name} {type(exc).__name__}", retryable=True) from None
        if response.status_code != 200:
            # 429: rate limit; 498: Groq flex capacity; 5xx: provider trouble. Worth trying another provider.
            retryable = response.status_code in (429, 498) or response.status_code >= 500
            raise LLMError(f"{self.name} {response.status_code}", retryable=retryable)
        data = response.json()
        return MeteredText(data["choices"][0]["message"].get("content") or "", self.name, self.model,
                           data.get("usage") or {}, "prompt_tokens", "completion_tokens")

    async def close(self):
        await self.client.aclose()


class OpenAILLM(OpenAICompatibleLLM):
    pass


class GroqLLM(OpenAICompatibleLLM):
    """Groq's free tier: https://console.groq.com. Its default model (gpt-oss-120b) reasons before answering;
    the reasoning counts toward the token limit, so it gets more room, thinks briefly and keeps the
    reasoning out of the reply."""

    name = "groq"
    url = "https://api.groq.com/openai/v1/chat/completions"
    max_tokens = 1500
    extra = {"reasoning_effort": "low", "include_reasoning": False}


class CerebrasLLM(OpenAICompatibleLLM):
    """Cerebras' free tier: https://cloud.cerebras.ai. Its default model reasons before answering,
    and the reasoning counts toward the token limit, so it gets more room and is told to think briefly."""

    name = "cerebras"
    url = "https://api.cerebras.ai/v1/chat/completions"
    max_tokens = 2000
    extra = {"reasoning_effort": "low"}


class FallbackLLM:
    """Ask `primary`; if it is rate-limited, over capacity or unreachable, ask `backup` instead."""

    def __init__(self, primary, backup):
        self.primary, self.backup = primary, backup

    async def __call__(self, system: str, messages: list[dict]) -> str:
        try:
            return await self.primary(system, messages)
        except LLMError as exc:
            if not exc.retryable:
                raise
            log.warning("%s, yedek modele geçiliyor", exc)
        return await self.backup(system, messages)

    async def close(self):
        await self.primary.close()
        await self.backup.close()


class EchoLLM:
    """Offline stand-in for development: no API key, predictable answers."""

    async def __call__(self, system: str, messages: list[dict]) -> str:
        last = messages[-1]["content"] if messages else ""
        question = last.split("MÜŞTERİ SORUSU:")[-1].strip()[:120]
        unsure = any(w in question.lower() for w in ("iade", "kırık", "şikayet", "bozuk"))
        return json.dumps({"answer": f"(deneme cevabı) Merhaba, sorunuz için teşekkürler: {question}",
                           "confident": not unsure, "note": "deneme modu" if unsure else ""}, ensure_ascii=False)

    async def close(self):
        return None


def make_llm(settings):
    provider = settings.llm_provider
    if provider == "groq":
        groq = GroqLLM(settings.groq_api_key, settings.groq_model)
        if settings.cerebras_api_key:
            return FallbackLLM(groq, CerebrasLLM(settings.cerebras_api_key, settings.cerebras_model))
        return groq
    if provider == "cerebras":
        return CerebrasLLM(settings.cerebras_api_key, settings.cerebras_model)
    if provider == "anthropic":
        return AnthropicLLM(settings.llm_api_key, settings.llm_model)
    if provider == "openai":
        return OpenAILLM(settings.llm_api_key, settings.llm_model)
    return EchoLLM()
