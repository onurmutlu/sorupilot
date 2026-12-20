"""Exercise the real Telegram and Trendyol clients with no outgoing traffic."""
import base64
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import STAGE_TRENDYOL_URL
from app.main import create_app
from tests.conftest import OWNER, TOKEN, callback, init_headers, make_settings, start_update


@pytest.mark.parametrize(("returned_id", "published_id", "expected"), [
    (42, 42, "answered"),
    (42, 43, "unverified"),
    (None, 42, "unverified"),
])
def test_stage_pilot_through_http_without_network(monkeypatch, returned_id, published_id, expected):
    qid = 1301
    detail_path = f"/integration/qna/sellers/777/questions/{qid}"
    answer_path = detail_path + "/answers"
    telegram, trendyol, submitted = [], [], []
    stage_state = {"status": "WAITING_FOR_ANSWER"}
    clients = []
    real_async_client = httpx.AsyncClient

    def outbound(request):
        url = request.url
        assert url.scheme == "https"
        if url.host == "api.telegram.org":
            assert request.method == "POST"
            assert url.path.startswith(f"/bot{TOKEN}/")
            method = url.path.rsplit("/", 1)[-1]
            telegram.append((method, json.loads(request.content)))
            result = {"message_id": len(telegram)} if method == "sendMessage" else True
            return httpx.Response(200, json={"ok": True, "result": result})
        assert url.host == "stageapigw.trendyol.com", f"Unexpected host: {url.host}"
        assert not url.query
        assert request.headers["user-agent"] == "777 - SiyahKare"
        assert request.headers["authorization"] == "Basic " + base64.b64encode(b"KEY:SECRET").decode()
        trendyol.append((request.method, url.path))
        if (request.method, url.path) == ("GET", detail_path):
            return httpx.Response(200, json={
                "id": qid, "text": "Etiket pakete dahil mi?", "productName": "Örnek kavanoz",
                **stage_state,
            })
        assert (request.method, url.path) == ("POST", answer_path)
        submitted.append(json.loads(request.content))
        stage_state["status"] = "WAITING_FOR_APPROVE"
        if returned_id is None:
            return httpx.Response(200)
        return httpx.Response(200, json={"answerId": returned_id})

    def local_client(**kwargs):
        client = real_async_client(transport=httpx.MockTransport(outbound), trust_env=False, **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(httpx, "AsyncClient", local_client)
    settings = make_settings(trendyol_environment="stage", trendyol_base_url=STAGE_TRENDYOL_URL,
                             trendyol_stage_question_id=qid, payment_text="")
    app = create_app(settings, background=False)
    answer = "Merhaba, bu örnekte etiketler pakete dahildir."
    owner = init_headers()
    webhook_headers = {"X-Telegram-Bot-Api-Secret-Token": settings.webhook_secret}

    with TestClient(app) as panel:
        def webhook(update):
            assert panel.post("/telegram/webhook", json=update, headers=webhook_headers).json() == {"ok": True}

        def poll():
            response = panel.post("/api/check-now", headers=owner)
            assert response.status_code == 200
            return response.json()

        def read():
            response = panel.get("/api/questions", headers=owner)
            assert response.status_code == 200
            rows = response.json()
            assert len(rows) == 1 and rows[0]["id"] == qid
            return rows[0]

        webhook(start_update())
        connect = panel.post("/api/connect", headers=owner,
                             json={"seller_id": "777", "api_key": "KEY", "api_secret": "SECRET"})
        assert connect.status_code == 200 and connect.json()["stage_question_id"] == qid
        assert poll()["new_questions"] == 1
        row = read()
        assert row["status"] == "pending" and row["draft"]
        assert trendyol == [("GET", detail_path)] * 2 and not submitted
        assert any(method == "sendMessage" and payload["chat_id"] == OWNER
                   and any(button["callback_data"] == f"ed:{qid}"
                           for button in (payload.get("reply_markup") or {}).get("inline_keyboard", [[]])[0]
                           if "callback_data" in button)
                   for method, payload in telegram)
        webhook(callback(f"ed:{qid}", user_id=999999))
        webhook(start_update(text=answer, update_id=2))
        assert submitted == []
        webhook(callback(f"ed:{qid}"))
        assert submitted == []
        webhook(start_update(text=answer, update_id=3))
        assert submitted == [{"text": answer}]
        assert read()["status"] == "submitted"
        assert poll()["week"]["answered"] == 0 and not read()["publication_confirmed"]

        stage_state.update(status="ANSWERED", answer={"id": published_id, "text": answer})
        assert poll()["week"]["answered"] == int(expected == "answered")
        row = read()
        assert row["status"] == expected
        assert row["publication_confirmed"] == (expected == "answered")
        webhook(callback(f"ok:{qid}"))
        assert submitted == [{"text": answer}]
        assert trendyol == [
            ("GET", detail_path), ("GET", detail_path), ("POST", answer_path),
            ("GET", detail_path), ("GET", detail_path),
        ]
        assert all(payload.get("chat_id") != 999999 for _, payload in telegram)
    assert clients and all(client.is_closed for client in clients)
