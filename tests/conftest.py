import json
import time
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from app import initdata
from app.config import Settings
from app.crypto import new_key
from app.main import create_app
from app.store import Store
from app.trendyol import TrendyolError

TOKEN = "123456:TEST"
OWNER = 500
ADMIN = 999


class FakeAPI:
    def __init__(self):
        self.calls = []
        self.next_id = 100

    async def __call__(self, method, **payload):
        self.calls.append((method, payload))
        if method == "sendMessage":
            self.next_id += 1
            return {"message_id": self.next_id}
        if method == "createInvoiceLink":
            return "https://t.me/$TESTINVOICE"
        return True

    def of(self, method):
        return [p for m, p in self.calls if m == method]


class FakeLLM:
    def __init__(self):
        self.outputs, self.prompts, self.error = [], [], False

    def say(self, answer="Merhaba, ürünümüz standart kalıptır, kendi numaranızı alabilirsiniz.", confident=True, note=""):
        self.outputs.append(json.dumps({"answer": answer, "confident": confident, "note": note}, ensure_ascii=False))

    async def __call__(self, system, messages):
        self.prompts.append((system, messages))
        if self.error:
            raise RuntimeError("model down")
        if self.outputs:
            return self.outputs.pop(0)
        return json.dumps({"answer": "Merhaba, bilgi için teşekkürler, yardımcı olalım.", "confident": True, "note": ""})

    async def close(self):
        return None


class FakeTrendyol:
    """Stands in for TrendyolClient; one instance shared by all stores in a test."""

    def __init__(self):
        self.questions, self.answers, self.products = [], [], {}
        self.fail_with = None
        self.answer_fail = None
        self.publications, self.status_checks = {}, []
        self.publication_failure = None
        self.creds = []
        self.seller_id = "777"
        self.history, self.windows, self.detail_calls = [], [], []

    def __call__(self, seller_id, api_key, api_secret):
        self.creds.append((seller_id, api_key, api_secret))
        self.seller_id = seller_id
        return self

    def add(self, qid, text="Kalıbı dar mı?", product="Spor Ayakkabı", pmid="AYK-1"):
        self.questions.append({"id": qid, "text": text, "product_name": product, "product_main_id": pmid,
                               "web_url": "https://www.trendyol.com/x", "image_url": "", "created_at": 1765000000000,
                               "status": "WAITING_FOR_ANSWER", "answer": ""})

    async def waiting_questions(self, size=50, page=0):
        if self.fail_with:
            raise self.fail_with
        answered = {qid for qid, _ in self.answers}
        return [q for q in self.questions if q["id"] not in answered]

    async def questions_between(self, start_ms, end_ms, page=0, size=50):
        if self.fail_with:
            raise self.fail_with
        self.windows.append((start_ms, end_ms, page))
        rows = [q for q in self.history if start_ms <= q["created_at"] <= end_ms]
        pages = max(1, -(-len(rows) // size))
        return rows[page * size:(page + 1) * size], pages

    async def check(self):
        return len(await self.waiting_questions())

    async def answer(self, qid, text):
        if self.answer_fail:
            raise self.answer_fail
        self.answers.append((qid, text))
        return str(10_000 + len(self.answers))

    async def question_by_id(self, qid):
        self.detail_calls.append(qid)
        if self.fail_with:
            raise self.fail_with
        for q in self.questions:
            if q["id"] == qid:
                return q
        raise TrendyolError(404, "Soru bulunamadı.")

    async def question_status(self, qid):
        self.status_checks.append(qid)
        if self.publication_failure:
            raise self.publication_failure
        return self.publications.get(qid, ("WAITING_FOR_APPROVE", "", ""))

    async def product(self, pmid):
        return self.products.get(pmid)


def make_settings(**over):
    base = dict(bot_token=TOKEN, webhook_secret="w" * 40, webapp_url="https://pilot.example",
                encryption_key=new_key(), llm_provider="echo", admin_ids=frozenset({ADMIN}),
                payment_text="IBAN TR00 0000", db_path=":memory:")
    base.update(over)
    return Settings(**base)


@pytest.fixture
def env(request):
    api, llm, ty = FakeAPI(), FakeLLM(), FakeTrendyol()
    settings = make_settings(**getattr(request, "param", {}))
    store = Store(":memory:")
    app = create_app(settings, store, api, llm, trendyol_factory=ty, background=False)
    with TestClient(app) as client:
        yield type("Env", (), dict(client=client, api=api, llm=llm, ty=ty, store=store, settings=settings,
                                    service=app.state.service))


def init_headers(user_id=OWNER, name="Ayşe"):
    fields = {"auth_date": str(int(time.time())),
              "user": json.dumps({"id": user_id, "first_name": name}, separators=(",", ":"))}
    fields["hash"] = initdata.sign(fields, TOKEN)
    return {"X-Telegram-Init-Data": urlencode(fields)}


def start_update(user_id=OWNER, text="/start", update_id=1):
    return {"update_id": update_id, "message": {"message_id": 1, "date": int(time.time()), "text": text,
            "chat": {"id": user_id, "type": "private"}, "from": {"id": user_id, "first_name": "Ayşe", "is_bot": False}}}


def callback(data, user_id=OWNER):
    return {"update_id": 9, "callback_query": {"id": "cb1", "data": data, "from": {"id": user_id}}}


def auth_error():
    return TrendyolError(401, "Trendyol API bilgileri reddedildi.")
