"""Local lexical retrieval. Suggestions are never automatically published."""
import re
import unicodedata

STOP = {"bir", "ve", "ile", "bu", "için", "merhaba", "acaba", "mi", "mı", "mu", "mü", "var", "ne"}


def tokens(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text).translate(str.maketrans({"I": "ı", "İ": "i"})).lower()
    return {word for word in re.findall(r"[^\W\d_]+", normalized) if len(word) >= 2 and word not in STOP}


def suggest(question: str, templates: list[dict], limit: int = 5) -> list[dict]:
    query = tokens(question)
    if not query:
        return []
    results = []
    for row in templates:
        title = tokens(row["title"])
        answer = tokens(row["answer"])
        score = (2 * len(query & title) + len(query & answer)) / (3 * len(query))
        if score > 0:
            results.append({**row, "match_score": round(score, 3)})
    return sorted(results, key=lambda row: (-row["match_score"], row["title"]))[:limit]
