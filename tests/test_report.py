import time

from app import report
from tests.conftest import ADMIN, OWNER, auth_error, init_headers, start_update

H = init_headers()
HOUR = 3_600_000


def q(qid, text, created, status="ANSWERED", answered=None, product="Spor Ayakkabı"):
    return {"id": qid, "text": text, "product_name": product, "product_main_id": "AYK-1",
            "web_url": "https://www.trendyol.com/x", "image_url": "", "created_at": created, "status": status,
            "answer": "Cevap" if status == "ANSWERED" else "", "answered_at": answered or 0}


def test_build_metrics():
    now = 1_766_000_000_000
    rows = [
        q(1, "Kalıbı dar mı?", now - 50 * HOUR, answered=now - 49.5 * HOUR),       # 0.5 h
        q(2, "Kargo ne zaman gelir?", now - 40 * HOUR, answered=now - 10 * HOUR),  # 30 h
        q(3, "Orijinal mi?", now - 30 * HOUR, answered=now - 28 * HOUR),           # 2 h
        q(4, "Stokta siyah var mı?", now - 5 * HOUR, status="WAITING_FOR_ANSWER"),
        q(4, "Stokta siyah var mı?", now - 5 * HOUR, status="WAITING_FOR_ANSWER"),  # duplicate across windows
    ]
    r = report.build(rows, now, 28)
    assert (r["total"], r["answered"], r["waiting"]) == (4, 3, 1)
    assert r["response"]["median_hours"] == 2.0
    assert r["response"]["within_1h_pct"] == 33 and r["response"]["over_24h_pct"] == 33
    assert r["waiting_oldest_hours"] == 5.0
    names = {t["name"] for t in r["topics"]}
    assert {"Beden / kalıp", "Kargo / teslimat", "Orijinallik / garanti", "Stok / renk"} <= names


def test_build_empty_store():
    r = report.build([], 1_766_000_000_000, 28)
    assert r["total"] == 0 and r["response"]["median_hours"] is None and r["waiting_oldest_hours"] is None


def test_samples_prefer_waiting_then_slowest_and_skip_duplicates():
    now = 1_766_000_000_000
    rows = [q(1, "Hızlı soru", now - 10 * HOUR, answered=now - 9.9 * HOUR),
            q(2, "Yavaş soru", now - 90 * HOUR, answered=now - 10 * HOUR),
            q(3, "Bekleyen soru", now - 3 * HOUR, status="WAITING_FOR_ANSWER"),
            q(4, "bekleyen soru!", now - 2 * HOUR, status="WAITING_FOR_ANSWER")]
    picked = [x["id"] for x in report.pick_samples(rows, limit=3)]
    assert picked == [3, 2, 1]


def connect(env):
    env.client.post("/telegram/webhook", json=start_update(),
                    headers={"X-Telegram-Bot-Api-Secret-Token": env.settings.webhook_secret})
    r = env.client.post("/api/connect", headers=H, json={"seller_id": "777", "api_key": "K", "api_secret": "S"})
    assert r.status_code == 200, r.text


def test_report_requires_login_and_connection(env):
    assert env.client.post("/api/report").status_code == 401
    r = env.client.post("/api/report", headers=H)
    assert r.status_code == 400 and "bağla" in r.json()["detail"]


def test_report_is_read_only_and_notifies(env):
    connect(env)
    now = int(time.time() * 1000)
    env.ty.history = [q(1, "Kalıbı dar mı?", now - 20 * 86400 * 1000, answered=now - 19 * 86400 * 1000),
                      q(2, "Kargo ne zaman?", now - 2 * HOUR, status="WAITING_FOR_ANSWER")]
    r = env.client.post("/api/report", headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2 and body["waiting"] == 1 and len(body["samples"]) == 2
    assert body["samples"][0]["question"] == "Kargo ne zaman?" and body["samples"][0]["draft"]
    assert env.ty.answers == []                           # nothing is published on Trendyol
    assert len({w[0] for w in env.ty.windows}) == 2         # 28 days fetched as two 14-day windows
    assert all(e - s <= 14 * 86400 * 1000 for s, e, _ in env.ty.windows)
    sent = env.api.of("sendMessage")
    assert any(m["chat_id"] == OWNER and "soru-cevap raporu" in m["text"] for m in sent)
    assert any(m["chat_id"] == ADMIN and "Ücretsiz rapor" in m["text"] for m in sent)
    calls = len(env.ty.windows)
    env.client.post("/api/report", headers=H)              # cached: no new Trendyol calls
    assert len(env.ty.windows) == calls


def test_report_surfaces_trendyol_errors(env):
    connect(env)
    env.ty.fail_with = auth_error()
    r = env.client.post("/api/report", headers=H)
    assert r.status_code == 400 and "reddedildi" in r.json()["detail"]


def test_report_pages_are_served(env):
    for path in ("/ucretsiz-rapor", "/rapor", "/static/report.js"):
        assert env.client.get(path).status_code == 200
    home = env.client.get("/").text
    assert 'id="rapor"' in home and "data-free-report" in home and "/static/report.js" in home
