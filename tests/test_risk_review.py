import asyncio
from unittest.mock import Mock, AsyncMock
import pytest
from app.assistant import requires_manual_review
from app.service import SoruPilot


@pytest.mark.parametrize("question", ["İADE istiyorum", "Ürün kırık geldi", "ŞİKAYET edeceğim", "Alerjim var", "Siparişi iptal edin"])
def test_risk(question):
    assert requires_manual_review(question)


def test_normal_question():
    assert not requires_manual_review("M beden stokta mı?")


def test_model_cannot_override_review():
    service = object.__new__(SoruPilot)
    service.store = Mock()
    service.store.style_examples.return_value = []
    service.store.knowledge_entries.return_value = []
    service.llm = AsyncMock(return_value='{"answer":"Merhaba, iade işleminiz yapılabilir.","confident":true}')
    result = asyncio.run(service.draft({"owner_id":1}, {"text":"İade istiyorum"}, {"title":"Ürün"}))
    assert not result.confident
