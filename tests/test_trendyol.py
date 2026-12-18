import asyncio
import base64
import json

import httpx
import pytest

from app import assistant
from app.trendyol import TrendyolClient, TrendyolError


def run(coro):
    return asyncio.run(coro)


def client_with(handler):
    return TrendyolClient("1234", "KEY", "SECRET", integrator="SiyahKare", client=httpx.AsyncClient(
        transport=httpx.MockTransport(handler)))


def test_requests_use_basic_auth_user_agent_and_documented_paths():
    seen = []

    def handler(request):
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"content": [
                {"id": 55, "text": "Stokta var mı?", "productName": "Kupa", "productMainId": "K1",
                 "webUrl": "https://www.trendyol.com/k", "creationDate": 1765000000000, "status": "WAITING_FOR_ANSWER"}]})
        return httpx.Response(200)

    c = client_with(handler)
    questions = run(c.waiting_questions())
    run(c.answer(55, "Merhaba, evet stokta mevcuttur."))
    get, post = seen
    assert get.url.host == "apigw.trendyol.com"
    assert get.url.path == "/integration/qna/sellers/1234/questions/filter"
    assert get.url.params["status"] == "WAITING_FOR_ANSWER"
    assert get.headers["User-Agent"] == "1234 - SiyahKare"
    assert get.headers["Authorization"] == "Basic " + base64.b64encode(b"KEY:SECRET").decode()
    assert post.url.path == "/integration/qna/sellers/1234/questions/55/answers"
    assert json.loads(post.content) == {"text": "Merhaba, evet stokta mevcuttur."}
    assert questions[0]["id"] == 55 and questions[0]["product_main_id"] == "K1"


def test_errors_do_not_leak_credentials():
    c = client_with(lambda r: httpx.Response(401, json={"exception": "ClientApiAuthenticationException"}))
    with pytest.raises(TrendyolError) as err:
        run(c.waiting_questions())
    assert err.value.auth_failed and "KEY" not in str(err.value) and "SECRET" not in str(err.value)


def test_answer_length_checked_before_request():
    c = client_with(lambda r: httpx.Response(200))
    with pytest.raises(TrendyolError):
        run(c.answer(1, "kısa"))


def test_product_summary():
    def handler(request):
        assert request.url.path == "/integration/product/sellers/1234/products/approved"
        assert request.url.params["productMainId"] == "K1"
        return httpx.Response(200, json={"content": [{
            "title": "Kupa", "brand": {"name": "Ev"}, "category": {"name": "Mutfak"},
            "description": "<p>Porselen &amp; bulaşık makinesinde yıkanabilir</p>",
            "attributes": [{"attributeName": "Hacim", "attributeValue": "350 ml"}],
            "variants": [{"barcode": "B1", "attributes": [{"attributeValue": "Beyaz"}],
                          "stock": {"quantity": 0}, "price": {"salePrice": 199}, "onSale": True}]}]})

    p = run(client_with(handler).product("K1"))
    assert p["description"] == "Porselen & bulaşık makinesinde yıkanabilir"
    assert p["attributes"] == ["Hacim: 350 ml"]
    assert p["variants"][0] == {"label": "Beyaz", "in_stock": False, "price": 199, "on_sale": True}


def test_parse_and_policy():
    d = assistant.parse('```json\n{"answer": "Merhaba, standart kalıptır.", "confident": true, "note": ""}\n```')
    assert d.confident and d.answer == "Merhaba, standart kalıptır."
    assert not assistant.parse("bozuk").confident
    assert not assistant.parse('{"answer": "Evet", "confident": true}').confident  # too short
    assert assistant.policy_problems("instagram hesabımızdan yazın") == ["Trendyol dışı kanal"]
    assert assistant.policy_problems("www.ornek.com adresine bakın")
    assert not assistant.policy_problems("Merhaba, 42 numara uygundur, 2 yıl garantilidir.")


def test_answer_id_and_followup_status_use_documented_endpoints():
    def handler(req):
        if req.method == "POST":
            assert req.url.path == "/integration/qna/sellers/1234/questions/55/answers"
            return httpx.Response(200, json={"answerId": 500})
        assert req.url.path == "/integration/qna/sellers/1234/questions/55"
        return httpx.Response(200, json={"id": 55, "status": "ANSWERED", "answer": {"id": 500},
                                         "rejectedAnswer": {"id": 499}})
    c = client_with(handler)
    assert run(c.answer(55, "Merhaba, evet stokta mevcuttur.")) == "500"
    assert run(c.question_status(55)) == ("ANSWERED", "500", "499")


def test_questions_between_sends_date_range_and_reads_answer_time():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"totalPages": 3, "content": [
            {"id": 7, "text": "Kalıbı nasıl?", "creationDate": 1765000000000, "status": "ANSWERED",
             "answer": {"text": "Standart kalıp.", "creationDate": 1765003600000}}]})

    rows, pages = run(client_with(handler).questions_between(1764000000000, 1765100000000, page=1))
    params = seen[0].url.params
    assert seen[0].method == "GET" and seen[0].url.path == "/integration/qna/sellers/1234/questions/filter"
    assert params["startDate"] == "1764000000000" and params["endDate"] == "1765100000000" and params["page"] == "1"
    assert "status" not in params
    assert pages == 3 and rows[0]["answered_at"] == 1765003600000 and rows[0]["answer"] == "Standart kalıp."
