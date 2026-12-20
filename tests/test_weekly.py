from app.weekly import report
from unittest.mock import Mock, call
from tests.conftest import init_headers


def test_weekly_comparison():
    store = Mock()
    store.daily_stats.side_effect = [
        [{"questions": 10, "answered": 8, "pending": 2, "failed": 0}],
        [{"questions": 6, "answered": 3, "pending": 3, "failed": 0}],
    ]
    now = 2000000
    result = report(store, 42, now)
    assert result["question_delta"] == 4
    assert result["answer_rate"] == 80
    assert store.daily_stats.call_args_list == [call(42, now-604800, now), call(42, now-1209600, now-604800)]


def test_weekly_empty(env):
    response = env.client.get("/api/analytics/weekly", headers=init_headers())
    assert response.status_code == 200
    assert response.json()["answer_rate"] == 0
