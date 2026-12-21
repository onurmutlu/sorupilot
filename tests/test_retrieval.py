from app.retrieval import suggest, tokens


def test_turkish_case():
    assert tokens("İADE IŞIK") == {"iade", "ışık"}


def test_relevant_reply_first():
    rows = [{"title": "Kargo", "answer": "Kargo iki iş günü."},
            {"title": "İade", "answer": "İade Trendyol üzerinden."}]
    assert suggest("Kargo ne zaman?", rows)[0]["title"] == "Kargo"
    assert suggest("Garanti süresi?", rows) == []


def test_empty_query():
    assert suggest("Merhaba", [{"title": "Merhaba", "answer": "Merhaba"}]) == []
