import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from app.service import SoruPilot


def test_missing_product_requires_manual_review():
    service = object.__new__(SoruPilot)
    service.store = Mock()
    service.store.style_examples.return_value = []
    service.store.knowledge_entries.return_value = []
    service.llm = AsyncMock(return_value='{"answer":"Merhaba, ürün stoklarımızda bulunmaktadır.","confident":true}')
    result = asyncio.run(service.draft({"owner_id": 1}, {"text": "Stok var mı?"}, None))
    assert not result.confident


def test_invalid_payments_never_extend_subscription():
    for currency, amount, account in [
        ("USD", 100, {"paid_until": 0}),
        ("XTR", 0, {"paid_until": 0}),
        ("XTR", -1, {"paid_until": 0}),
        ("XTR", "100", {"paid_until": 0}),
        ("XTR", 100, None),
    ]:
        service = object.__new__(SoruPilot)
        service.store = Mock()
        service.store.store.return_value = account
        asyncio.run(service.on_payment(1, {
            "telegram_payment_charge_id": "test",
            "invoice_payload": "sub:1",
            "currency": currency,
            "total_amount": amount,
        }))
        service.store.add_payment.assert_not_called()
        service.store.update_store.assert_not_called()


def test_knowledge_requires_manual_review():
    service = object.__new__(SoruPilot)
    service.store = Mock()
    service.store.style_examples.return_value = []
    service.store.knowledge_entries.return_value = [{"title": "Kargo", "facts": "Kargo iki iş günü."}]
    service.llm = AsyncMock(return_value='{"answer":"Merhaba, kargo iki iş günü içinde gönderilir.","confident":true}')
    result = asyncio.run(service.draft({"owner_id": 1}, {"text": "Kargo ne zaman?"}, {"title": "Ürün"}))
    assert not result.confident
    assert "Kargo iki iş günü." in service.llm.call_args.args[0]
    service.store.knowledge_entries.assert_called_once_with(1)
