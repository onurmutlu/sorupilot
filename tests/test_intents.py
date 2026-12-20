from app.intents import classify, summarize
from tests.conftest import init_headers


def test_multi_label():
    assert set(classify("KARGO ve İADE nasıl oluyor?")) == {"shipping", "returns"}


def test_summary():
    result = summarize([{"text": "Beden ölçüsü?"}, {"text": "Stok var mı?"}, {"text": "Merhaba"}])
    assert result["questions"] == 3
    assert result["counts"]["size"] == 1
    assert result["counts"]["stock"] == 1
    assert result["counts"]["other"] == 1


def test_api(env):
    response = env.client.get("/api/analytics/intents", headers=init_headers())
    assert response.status_code == 200
    assert response.json()["questions"] == 0
    assert env.client.get("/api/analytics/intents?days=8", headers=init_headers()).status_code == 400
