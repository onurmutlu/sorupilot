from app.quality import assess


def test_clean_answer():
    result = assess("Merhaba, ürün standart kalıptır.", True, True)
    assert result["score"] == 100
    assert not result["review_required"]


def test_missing_product():
    result = assess("Merhaba, kontrol edip dönüş yapacağız.", False, False)
    assert result["score"] == 55
    assert "missing_product" in result["flags"]
    assert result["review_required"]


def test_policy_violation():
    result = assess("Bize WhatsApp üzerinden ulaşabilirsiniz.", True, True)
    assert result["score"] <= 50
    assert "policy" in result["flags"]


def test_empty_answer():
    assert assess("", False, False)["review_required"]
