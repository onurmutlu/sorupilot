"""Free Q&A report: what a store's last weeks of Trendyol questions look like.

Pure functions only; fetching and drafting live in service.SoruPilot.report().
Every number here is computed from the seller's own questions. No estimates of
revenue or lost sales are made, on purpose.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter

ANSWERED = {"ANSWERED"}
WAITING = {"WAITING_FOR_ANSWER"}
HOUR_MS = 3_600_000

# Simple keyword topics. Order matters: the first match wins.
TOPICS: list[tuple[str, tuple[str, ...]]] = [
    ("Beden / kalıp", ("beden", "kalıp", "kalip", "numara", "dar mı", "bol mu", "boy", "kilo", "ölçü", "olcu", "small",
                       "medium", "large", " xl", " xs")),
    ("Kargo / teslimat", ("kargo", "teslim", "ne zaman gelir", "gönderi", "gonderi", "ulaş", "ulas", "hızlı", "kaç gün")),
    ("Stok / renk", ("stok", "renk", "rengi", "gelecek mi", "tükendi", "tukendi", "var mı", "kalmadı")),
    ("İade / değişim", ("iade", "değişim", "degisim", "değiştir", "degistir", "geri")),
    ("Orijinallik / garanti", ("orijinal", "original", "sahte", "garanti", "fatura", "ithalatçı")),
    ("Kullanım / içerik", ("nasıl kullan", "kullanım", "içeri", "iceri", "malzeme", "kumaş", "kumas", "yıkan", "yikan",
                           "uyumlu", "uyar mı", "çalışır", "calisir", "şarj", "sarj", "pil", "watt", "ml", "gram")),
]
OTHER = "Diğer"


def topic_of(text: str) -> str:
    t = f" {text.lower()} "
    for name, words in TOPICS:
        if any(w in t for w in words):
            return name
    return OTHER


def _hours(ms: int) -> float:
    return round(ms / HOUR_MS, 1)


def build(questions: list[dict], now_ms: int, days: int) -> dict:
    """Summarize normalized questions (see trendyol.normalize_question)."""
    seen: dict[int, dict] = {}
    for q in questions:
        seen[q["id"]] = q  # windows can overlap at the edges
    items = list(seen.values())

    answered = [q for q in items if q.get("status") in ANSWERED]
    waiting = [q for q in items if q.get("status") in WAITING]
    other = len(items) - len(answered) - len(waiting)

    response_ms = [q["answered_at"] - q["created_at"] for q in answered
                   if q.get("answered_at") and q.get("created_at") and q["answered_at"] >= q["created_at"]]
    waiting_age_ms = [now_ms - q["created_at"] for q in waiting if q.get("created_at")]

    def share(part: int) -> int:
        return round(part * 100 / len(response_ms)) if response_ms else 0

    products = Counter(q.get("product_name") or "—" for q in items)
    topics = Counter(topic_of(q.get("text", "")) for q in items)

    # Night/weekend questions: asked between 20:00 and 08:00 Turkey time, or on Sat/Sun.
    def off_hours(ms: int) -> bool:
        local = (ms // 1000 + 3 * 3600)  # UTC+3, Turkey has no DST
        hour = (local // 3600) % 24
        weekday = (local // 86400 + 3) % 7  # 1970-01-01 was a Thursday -> 0=Mon
        return hour >= 20 or hour < 8 or weekday >= 5

    off = sum(1 for q in items if q.get("created_at") and off_hours(q["created_at"]))

    return {
        "days": days,
        "total": len(items),
        "answered": len(answered),
        "waiting": len(waiting),
        "other": other,
        "per_day": round(len(items) / days, 1) if days else 0,
        "response": {
            "measured": len(response_ms),
            "median_hours": _hours(int(statistics.median(response_ms))) if response_ms else None,
            "average_hours": _hours(int(statistics.fmean(response_ms))) if response_ms else None,
            "within_1h_pct": share(sum(1 for x in response_ms if x <= HOUR_MS)),
            "over_24h_pct": share(sum(1 for x in response_ms if x > 24 * HOUR_MS)),
        },
        "waiting_oldest_hours": _hours(max(waiting_age_ms)) if waiting_age_ms else None,
        "off_hours_pct": round(off * 100 / len(items)) if items else 0,
        "top_products": [{"name": n, "count": c} for n, c in products.most_common(5)],
        "topics": [{"name": n, "count": c} for n, c in topics.most_common()],
    }


def pick_samples(questions: list[dict], limit: int = 3) -> list[dict]:
    """Questions to draft example answers for: waiting ones first (oldest first), then the slowest answered ones."""
    waiting = sorted((q for q in questions if q.get("status") in WAITING and q.get("text")),
                     key=lambda q: q.get("created_at") or 0)
    slow = sorted((q for q in questions if q.get("status") in ANSWERED and q.get("text") and q.get("answered_at")),
                  key=lambda q: (q.get("answered_at") or 0) - (q.get("created_at") or 0), reverse=True)
    out, seen = [], set()
    for q in waiting + slow:
        key = re.sub(r"\W+", " ", q["text"].lower()).strip()
        if key in seen:
            continue
        seen.add(key)
        out.append(q)
        if len(out) == limit:
            break
    return out


def telegram_summary(r: dict) -> str:
    resp = r["response"]
    lines = [f"📊 Son {r['days']} günün soru-cevap raporu",
             f"Toplam soru: {r['total']} (günde ~{r['per_day']})",
             f"Cevaplanan: {r['answered']} · Bekleyen: {r['waiting']}"]
    if resp["median_hours"] is not None:
        lines.append(f"Ortanca cevap süresi: {resp['median_hours']} saat · 24 saati geçen: %{resp['over_24h_pct']}")
    if r["waiting_oldest_hours"] is not None:
        lines.append(f"En eski bekleyen soru: {r['waiting_oldest_hours']} saattir cevapsız")
    lines.append(f"Akşam/gece/hafta sonu gelen: %{r['off_hours_pct']}")
    if r["topics"]:
        lines.append("En sık konu: " + ", ".join(f"{t['name']} ({t['count']})" for t in r["topics"][:3]))
    return "\n".join(lines)
