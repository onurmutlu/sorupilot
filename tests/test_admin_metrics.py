import time
from app.store import Store
from tests.conftest import init_headers


def test_admin_metrics_auth(env):
    assert env.client.get("/api/admin/metrics").status_code == 401
    assert env.client.get("/api/admin/metrics", headers=init_headers(987654321)).status_code == 403


def test_admin_metrics_aggregate():
    store = Store(":memory:")
    store.ensure_store(1, "Private Name")
    store.ensure_store(2)
    result = store.admin_metrics(int(time.time()))
    assert result["accounts"]["total"] == 2
    assert result["accounts"]["paid"] == 0
    assert "Private Name" not in str(result)
