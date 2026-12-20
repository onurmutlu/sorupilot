"""Import operator-verified, aggregate store observations without customer PII."""
import json
import math
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit



def shop_url(raw):
    p = urlsplit(raw)
    if (p.scheme != "https" or p.netloc.lower() not in
            ("www.trendyol.com", "trendyol.com") or not p.path.startswith("/magaza/")):
        raise ValueError("Expected HTTPS Trendyol store URL")
    return urlunsplit(("https", "www.trendyol.com", p.path.rstrip("/"), "", ""))


def store_identity(url):
    # Known store URLs can carry a stable numeric merchant suffix.
    # Do not guess identities for other URL patterns.
    match = re.fullmatch(r"/magaza/[^/]+-m-(\d+)", urlsplit(url).path, re.I)
    return ("merchant", int(match.group(1))) if match else ("url", url)


def number(value, field):
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f"Invalid {field}")
    return value


def import_snapshot(db, path, score):
    """Replace store metrics with a newer verified snapshot; never change CRM status."""
    with open(path, encoding="utf-8") as f:
        rows = json.load(f)
    return import_rows(db, rows, score)


def import_rows(db, rows, score, source="operator_snapshot"):
    if not isinstance(rows, list) or len(rows) > 300:
        raise ValueError("Expected a list of at most 300 store observations")
    imported = skipped = 0
    seen = set()
    with db:
        db.execute("BEGIN IMMEDIATE")
        identities = {}
        for store_id, stored_url in db.execute("SELECT id,store_url FROM stores"):
            identities.setdefault(store_identity(stored_url), []).append((store_id,stored_url))
        for row in rows:
            url = shop_url(row["store_url"])
            identity = store_identity(url)
            if identity in seen:
                raise ValueError("Duplicate store identity in snapshot")
            seen.add(identity)
            aliases = identities.get(identity, [])
            if len(aliases) > 1:
                raise ValueError("Ambiguous existing merchant identity; resolve duplicates manually")
            if aliases:
                url = aliases[0][1]  # preserve existing CRM ID and opt-out records

            name = row["name"].strip()
            category = row.get("category", "").strip()
            if not name or len(name) > 200 or len(category) > 100:
                raise ValueError("Invalid store name or category")
            observed = datetime.fromisoformat(row["observed_at"])
            if observed.tzinfo is None or observed > datetime.now(timezone.utc):
                raise ValueError("Observation must be timezone-aware and not in the future")
            observed = observed.astimezone(timezone.utc).isoformat()
            total, unanswered = row["total_questions"], row["unanswered_count"]
            if type(total) is not int or type(unanswered) is not int or not 0 <= unanswered <= total:
                raise ValueError("Invalid question counts")
            median = number(row.get("median_response_hours"), "median_response_hours")
            oldest = number(row.get("oldest_unanswered_hours"), "oldest_unanswered_hours")
            if unanswered == 0 and oldest not in (None, 0):
                raise ValueError("No unanswered questions: oldest delay must be zero or null")
            current = db.execute("SELECT id,status,last_scanned_at FROM stores WHERE store_url=?", (url,)).fetchone()
            if current and (current[1] in ("do_not_contact", "rejected") or
                            (current[2] and current[2] >= observed)):
                skipped += 1
                continue
            db.execute("""INSERT INTO stores(name,store_url,category,last_scanned_at,score,total_questions,
                        unanswered_count,median_response_hours,oldest_unanswered_hours)
                        VALUES(?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(store_url) DO UPDATE SET name=excluded.name,
                        category=excluded.category,last_scanned_at=excluded.last_scanned_at,
                        score=excluded.score,total_questions=excluded.total_questions,
                        unanswered_count=excluded.unanswered_count,
                        median_response_hours=excluded.median_response_hours,
                        oldest_unanswered_hours=excluded.oldest_unanswered_hours""",
                       (name,url,category,observed,score(total,unanswered,median,oldest),
                        total,unanswered,median,oldest))
            if current and current[1] in ("drafted", "approved"):
                db.execute("DELETE FROM drafts WHERE store_id=?", (current[0],))
                db.execute("UPDATE stores SET status='new' WHERE id=?", (current[0],))
                db.execute("INSERT INTO events(store_id,type,payload) VALUES(?, 'draft_invalidated', ?)",
                           (current[0], json.dumps({"observed_at": observed})))
            db.execute("""INSERT INTO events(store_id,type,payload)
                       SELECT id,'snapshot_imported',? FROM stores WHERE store_url=?""",
                       (json.dumps({"source":source,"observed_at": observed, "total_questions": total,
                                    "unanswered_count": unanswered}),url))
            imported += 1
    return imported, skipped
