"""Deterministic multi-label customer intent classification."""
from .retrieval import tokens

KEYWORDS = {
    "shipping": ("kargo", "teslim", "gönder", "ulaş"),
    "returns": ("iade", "değişim", "iptal"),
    "size": ("beden", "numara", "kalıp", "ölçü"),
    "stock": ("stok", "tüken", "mevcut"),
    "price": ("fiyat", "indirim", "kampanya"),
    "warranty": ("garanti", "servis"),
    "product": ("malzeme", "kumaş", "özellik", "renk", "uyum"),
}


def classify(question: str) -> list[str]:
    words = tokens(question)
    labels = [label for label, stems in KEYWORDS.items()
              if any(word.startswith(stem) for word in words for stem in stems)]
    return labels or ["other"]


def summarize(questions: list[dict]) -> dict:
    counts = {label: 0 for label in (*KEYWORDS, "other")}
    for row in questions:
        for label in classify(row["text"]):
            counts[label] += 1
    return {"questions": len(questions), "counts": counts, "multi_label": True}
