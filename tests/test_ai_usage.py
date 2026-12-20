from app.llm import MeteredText
from app.store import Store
from tests.conftest import init_headers


def test_metered_text():
    value = MeteredText("answer", "openai", "test", {"prompt_tokens": 12, "completion_tokens": 5}, "prompt_tokens", "completion_tokens")
    assert value == "answer"
    assert (value.input_tokens, value.output_tokens) == (12, 5)


def test_usage_isolation():
    store = Store(":memory:")
    store.record_ai_usage(1, "openai", "test", 12, 5)
    store.record_ai_usage(1, "openai", "test", None, None)
    store.record_ai_usage(2, "openai", "test", 999, 999)
    row = store.ai_usage(1, 0)[0]
    assert (row["calls"], row["measured_calls"], row["input_tokens"], row["output_tokens"]) == (2, 1, 12, 5)


def test_usage_endpoint(env):
    response = env.client.get("/api/analytics/ai-usage", headers=init_headers())
    assert response.status_code == 200
    assert response.json()["cost_usd"] is None
