"""Bounded, network-free daily queue and versioned Growth Engine handoff."""
import hashlib
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .crm import _draft

TZ = ZoneInfo("Europe/Istanbul")
MAX_DAILY = 15
MAX_AGE_DAYS = 7
MIN_SCORE = 25


def daily(db, limit=MAX_DAILY, now=None):
    """Prepare fresh leads once under a persistent daily budget. Never send."""
    if type(limit) is not int or not 1 <= limit <= MAX_DAILY:
        raise ValueError("Daily draft limit must be 1–15")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Timestamp needs timezone")
    local = now.astimezone(TZ)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc = start.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    freshness = (now.astimezone(timezone.utc) - timedelta(days=MAX_AGE_DAYS)).isoformat()
    with db:
        db.execute("BEGIN IMMEDIATE")
        count = db.execute("""SELECT COUNT(*) FROM events
                           WHERE type='draft_created' AND created_at>=?""", (start_utc,)).fetchone()[0]
        remaining = max(0,limit-count)
        ids = db.execute("""SELECT id FROM stores
                         WHERE status='new' AND score>=? AND total_questions>=5
                         AND unanswered_count>0 AND last_scanned_at>=?
                         AND last_scanned_at<=?
                         AND NOT EXISTS(SELECT 1 FROM events WHERE store_id=stores.id
                           AND type='draft_created' AND created_at>=?)
                         ORDER BY score DESC,id LIMIT ?""",
                         (MIN_SCORE,freshness,now.astimezone(timezone.utc).isoformat(),start_utc,remaining)).fetchall()
        for (store_id,) in ids:
            _draft(db,store_id)
    return {"date":local.date().isoformat(),"prepared":[i[0] for i in ids],
            "daily_limit":limit,"used":count+len(ids),"external_calls":0}


def stable_id(url):
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def handoff(db):
    """Versioned full snapshot; downstream must honor suppression tombstones."""
    columns = ("name","store_url","category","score","status","observed_at","total_questions","unanswered_count")
    rows = db.execute("""SELECT name,store_url,category,score,status,last_scanned_at,
                         total_questions,unanswered_count FROM stores ORDER BY id""")
    leads, suppression = [], []
    for row in rows:
        data = dict(zip(columns,row))
        lead_id = stable_id(data["store_url"])
        if data["status"] in ("rejected","do_not_contact"):
            suppression.append({"lead_id":lead_id,"status":data["status"]})
        else:
            leads.append({"lead_id":lead_id,**data})
    return {"schema_version":1,"source":"sorupilot-lead-agent","kind":"full_snapshot",
            "generated_at":datetime.now(timezone.utc).isoformat(),
            "leads":leads,"suppression":suppression}
