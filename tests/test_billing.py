from tests.conftest import init_headers


def test_billing_requires_auth(env):
    assert env.client.get("/api/billing").status_code == 401


def test_billing_empty(env):
    response = env.client.get("/api/billing", headers=init_headers())
    assert response.status_code == 200
    data = response.json()
    assert data["payments"] == []
    assert data["history_limit"] == 100
    assert data["paid_until"] == 0
