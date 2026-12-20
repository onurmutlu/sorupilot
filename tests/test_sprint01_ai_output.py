import json

import pytest

from app.assistant import Draft, check, parse
from app.trendyol import MAX_ANSWER


@pytest.mark.parametrize("answer", [1234567890123, ["geçerli görünen cevap"], {"text": "cevap"}, None])
def test_non_string_answer_requires_review(answer):
    draft = parse(json.dumps({"answer": answer, "confident": True}))
    assert draft.answer == ""
    assert draft.confident is False


def test_oversized_answer_requires_review():
    draft = check(Draft("a" * (MAX_ANSWER + 1), True, ""))
    assert len(draft.answer) == MAX_ANSWER
    assert draft.confident is False


def test_valid_answer_preserves_confidence():
    draft = parse(json.dumps({"answer": "Merhaba, ürün stoklarımızda bulunmaktadır.", "confident": True}))
    assert draft.confident is True
