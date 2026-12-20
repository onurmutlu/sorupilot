from tests.conftest import init_headers


def test_template_crud(env):
    h = init_headers()
    other = init_headers(777)
    data = {"title": "Kargo", "answer": "Siparişiniz iki iş günü içinde kargoya verilir."}
    assert env.client.put("/api/templates", headers=h, json=data).status_code == 200
    assert env.client.get("/api/templates", headers=other).json() == []
    assert env.client.delete("/api/templates", headers=other, params={"title": "Kargo"}).status_code == 404
    assert env.client.get("/api/templates", headers=h).json()[0]["answer"] == data["answer"]
    assert env.client.delete("/api/templates", headers=h, params={"title": "Kargo"}).json() == []


def test_template_policy(env):
    data = {"title": "Contact", "answer": "WhatsApp üzerinden bize ulaşın."}
    assert env.client.put("/api/templates", headers=init_headers(), json=data).status_code == 400
