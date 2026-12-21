from tests.conftest import init_headers


def test_knowledge_crud(env):
    h = init_headers()
    other = init_headers(777)
    entry = {"title": "Kargo", "facts": "Kargo iki iş günü içinde gönderilir."}
    assert env.client.put("/api/knowledge", headers=h, json=entry).status_code == 200
    assert env.client.get("/api/knowledge", headers=other).json() == []
    assert env.client.delete("/api/knowledge", headers=other, params={"title": "Kargo"}).status_code == 404
    assert env.client.get("/api/knowledge", headers=h).json() == [entry]
    assert env.client.delete("/api/knowledge", headers=h, params={"title": "Kargo"}).json() == []


def test_knowledge_blank(env):
    assert env.client.put("/api/knowledge", headers=init_headers(), json={"title": " ", "facts": "test"}).status_code == 400
