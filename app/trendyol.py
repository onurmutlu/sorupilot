"""Trendyol Partner API client: customer questions (Q&A) and product lookups.

Docs: https://developers.trendyol.com/v2.0/docs/authorization
      https://developers.trendyol.com/v2.0/docs/getting-customer-questions
      https://developers.trendyol.com/v2.0/docs/answering-customer-questions
      https://developers.trendyol.com/v2.0/docs/product-filtering-approved-products-v2

Every request carries HTTP Basic auth (API Key : API Secret) and the mandatory
User-Agent "{sellerId} - {IntegratorName}"; without it Trendyol answers 403.
The seller ID travels in the URL path. Credentials never appear in errors or logs.
"""
from __future__ import annotations

import html
import re
import time

import httpx

MIN_ANSWER, MAX_ANSWER = 10, 2000
WAITING = "WAITING_FOR_ANSWER"


class TrendyolError(Exception):
    def __init__(self, status: int | None, message: str):
        super().__init__(message)
        self.status = status

    @property
    def auth_failed(self) -> bool:
        return self.status in (401, 403)


class TrendyolClient:
    def __init__(self, seller_id: str | int, api_key: str, api_secret: str, integrator: str = "SiyahKare",
                 base_url: str = "https://apigw.trendyol.com", client: httpx.AsyncClient | None = None):
        self.seller_id = str(seller_id).strip()
        if not self.seller_id.isdigit():
            raise ValueError("Satıcı ID sadece rakamlardan oluşmalı")
        self.base_url = base_url.rstrip("/")
        self._auth = httpx.BasicAuth(api_key.strip(), api_secret.strip())
        self._headers = {"User-Agent": f"{self.seller_id} - {integrator}", "Accept": "application/json"}
        self._own_client = client is None
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(30.0))

    async def _request(self, method: str, path: str, **kwargs):
        url = f"{self.base_url}{path}"
        try:
            response = await self._client.request(method, url, auth=self._auth, headers=self._headers, **kwargs)
        except httpx.HTTPError as exc:
            raise TrendyolError(None, f"Trendyol'a ulaşılamadı ({type(exc).__name__})") from None
        if 300 <= response.status_code < 400:
            raise TrendyolError(response.status_code, "Trendyol beklenmeyen bir yönlendirme döndürdü.")
        if response.status_code in (401, 403):
            raise TrendyolError(response.status_code,
                                "Trendyol API bilgileri reddedildi. Satıcı ID, API Key ve API Secret'ı kontrol et.")
        if response.status_code == 429:
            raise TrendyolError(429, "Trendyol istek sınırı aşıldı, biraz sonra tekrar denenecek.")
        if response.status_code >= 400:
            raise TrendyolError(response.status_code, f"Trendyol hata döndü ({response.status_code}): "
                                                      f"{_error_text(response)}")
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            return None

    async def waiting_questions(self, size: int = 50, page: int = 0) -> list[dict]:
        """Questions still waiting for an answer, oldest first (last week by default)."""
        data = await self._request(
            "GET", f"/integration/qna/sellers/{self.seller_id}/questions/filter",
            params={"status": WAITING, "page": page, "size": size,
                    "orderByField": "CreatedDate", "orderByDirection": "ASC"})
        return _question_rows(data)

    async def answered_questions(self, size: int = 20, days: int = 14) -> list[dict]:
        """Recent answered questions, used to learn the store's tone."""
        end = int(time.time() * 1000)
        data = await self._request(
            "GET", f"/integration/qna/sellers/{self.seller_id}/questions/filter",
            params={"status": "ANSWERED", "page": 0, "size": size, "startDate": end - days * 86400000,
                    "endDate": end, "orderByField": "CreatedDate", "orderByDirection": "DESC"})
        return _question_rows(data)

    async def questions_between(self, start_ms: int, end_ms: int, page: int = 0, size: int = 50) -> tuple[list[dict], int]:
        """All questions (any status) created in [start_ms, end_ms], one page. Returns (questions, total_pages).

        Read-only: used by the free Q&A report. Callers keep each window to 14 days or less.
        """
        data = await self._request(
            "GET", f"/integration/qna/sellers/{self.seller_id}/questions/filter",
            params={"startDate": int(start_ms), "endDate": int(end_ms), "page": page, "size": size,
                    "orderByField": "CreatedDate", "orderByDirection": "ASC"})
        rows = _question_rows(data)
        try:
            pages = int(data.get("totalPages") or 0)
        except (TypeError, ValueError):
            pages = 0
        return rows, pages

    async def answer(self, question_id: int | str, text: str) -> str:
        text = text.strip()
        if not MIN_ANSWER <= len(text) <= MAX_ANSWER:
            raise TrendyolError(400, f"Cevap {MIN_ANSWER}-{MAX_ANSWER} karakter olmalı")
        data = await self._request(
            "POST", f"/integration/qna/sellers/{self.seller_id}/questions/{int(question_id)}/answers",
            json={"text": text})
        return answer_id(data, "answerId")

    async def question_status(self, question_id: int) -> tuple[str, str, str]:
        data = await self._request("GET", f"/integration/qna/sellers/{self.seller_id}/questions/{question_id}")
        if not isinstance(data, dict) or str(data.get("id")) != str(question_id):
            raise TrendyolError(None, "Trendyol soru durumu doğrulanamadı.")
        return (str(data.get("status") or ""), answer_id(data.get("answer")),
                answer_id(data.get("rejectedAnswer")))

    async def product(self, product_main_id: str) -> dict | None:
        """Approved product by productMainId, flattened to what the assistant needs."""
        if not product_main_id:
            return None
        data = await self._request("GET", f"/integration/product/sellers/{self.seller_id}/products/approved",
                                   params={"productMainId": product_main_id, "page": 0, "size": 1})
        content = (data or {}).get("content") or []
        return summarize_product(content[0]) if content else None

    async def check(self) -> int:
        """Verify credentials; returns the number of waiting questions."""
        return len(await self.waiting_questions(size=50))

    async def close(self) -> None:
        if self._own_client:
            await self._client.aclose()


def answer_id(data: object, key: str = "id") -> str:
    value = str(data.get(key, "")) if isinstance(data, dict) else ""
    return value if value.isascii() and value.isdecimal() and len(value) <= 30 else ""


def _error_text(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(data, dict):
        errors = data.get("errors")
        if isinstance(errors, list) and errors:
            first = errors[0]
            return str(first.get("message") or first.get("key") or first)[:200]
        return str(data.get("message") or data.get("exception") or data)[:200]
    return str(data)[:200]


def _question_rows(data: object) -> list[dict]:
    """Only an explicit empty page can verify a store with zero questions."""
    message = "Trendyol soru listesi doğrulanamadı. Lütfen biraz sonra tekrar dene."
    if not isinstance(data, dict) or not isinstance(data.get("content"), list):
        raise TrendyolError(None, message)
    rows = []
    for question in data["content"]:
        if not answer_id(question):
            raise TrendyolError(None, message)
        try:
            rows.append(normalize_question(question))
        except (TypeError, ValueError, OverflowError):
            raise TrendyolError(None, message) from None
    return rows


def normalize_question(q: dict) -> dict:
    """Trendyol question → the fields SoruPilot uses (tolerant of missing keys)."""
    return {
        "id": int(q["id"]),
        "text": str(q.get("text") or "").strip(),
        "product_name": str(q.get("productName") or "").strip(),
        "product_main_id": str(q.get("productMainId") or "").strip(),
        "web_url": str(q.get("webUrl") or "").strip(),
        "image_url": str(q.get("imageUrl") or "").strip(),
        "created_at": int(q.get("creationDate") or 0),
        "status": str(q.get("status") or ""),
        "answer": str(((q.get("answer") or {}).get("text")) or "") if isinstance(q.get("answer"), dict) else "",
        "answered_at": _ms((q.get("answer") or {}).get("creationDate")) if isinstance(q.get("answer"), dict) else 0,
    }


def _ms(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


_TAGS = re.compile(r"<[^>]+>")


def _plain(text: str, limit: int) -> str:
    text = html.unescape(_TAGS.sub(" ", text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def summarize_product(p: dict) -> dict:
    attrs = [f"{a.get('attributeName')}: {a.get('attributeValue')}" for a in p.get("attributes") or []
             if a.get("attributeName") and a.get("attributeValue")]
    variants = []
    for v in (p.get("variants") or [])[:30]:
        label = ", ".join(str(a.get("attributeValue")) for a in v.get("attributes") or [] if a.get("attributeValue"))
        stock = (v.get("stock") or {}).get("quantity")
        price = (v.get("price") or {}).get("salePrice")
        variants.append({"label": label or v.get("barcode", ""), "in_stock": bool(stock), "price": price,
                         "on_sale": v.get("onSale", True)})
    return {
        "title": str(p.get("title") or ""),
        "brand": str((p.get("brand") or {}).get("name") or ""),
        "category": str((p.get("category") or {}).get("name") or ""),
        "description": _plain(p.get("description") or "", 1500),
        "attributes": attrs[:40],
        "variants": variants,
    }
