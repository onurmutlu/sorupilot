"""On-demand weekly report, no external calls."""
def report(store, owner_id: int, now: int) -> dict:
    def period(start, end):
        rows = store.daily_stats(owner_id, start, end)
        return {"questions": sum(r["questions"] for r in rows),
                "answered": sum(r["answered"] for r in rows),
                "pending": sum(r["pending"] for r in rows),
                "failed": sum(r["failed"] for r in rows)}
    current = period(now - 7 * 86400, now)
    previous = period(now - 14 * 86400, now - 7 * 86400)
    return {"current": current, "previous": previous,
            "question_delta": current["questions"] - previous["questions"],
            "answer_rate": round(100 * current["answered"] / current["questions"], 1) if current["questions"] else 0,
            "period_days": 7, "generated_at": now,
            "note": "Cevap sayısı eski, yayın teyidi olmayan kayıtları da içerebilir."}
