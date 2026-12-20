"""Operator-only local CRM. No network calls or message delivery."""
import json

NEXT = {
    "approved": {"contacted"}, "contacted": {"replied"},
    "replied": {"trial"}, "trial": {"customer"},
}
TERMINAL = {"rejected", "do_not_contact"}


def event(db, store_id, kind, payload):
    db.execute("INSERT INTO events(store_id,type,payload) VALUES(?,?,?)",
               (store_id, kind, json.dumps(payload, ensure_ascii=False)))


CTA = {
    "demo": "İsterseniz kısa bir ürün demosu paylaşabiliriz.",
    "trial": "İsterseniz deneme süreci hakkında bilgi paylaşabiliriz.",
    "discussion": "Uygunsa ihtiyaçlarınızı birlikte değerlendirebiliriz.",
}


def draft(db, store_id, tone="demo", expected_observed=None):
    with db:
        db.execute("BEGIN IMMEDIATE")
        return _draft(db, store_id, tone, expected_observed)


def _draft(db, store_id, tone="demo", expected_observed=None):
    """Caller holds a write transaction."""
    row = db.execute("""SELECT status,total_questions,unanswered_count,last_scanned_at
                      FROM stores WHERE id=?""", (store_id,)).fetchone()
    if not row or row[0] != "new" or row[1] < 5 or not row[3]:
        raise ValueError("Only new stores with at least five observed questions are eligible")
    _, total, unanswered, observed = row
    if expected_observed is not None and expected_observed != observed:
        raise ValueError("Observation changed; generate a fresh draft")
    if tone not in CTA:
        raise ValueError("Unknown draft style")
    message = (
        f"Merhaba, {observed[:10]} tarihli mağaza incelememizde "
        f"{total} sorunun {unanswered} tanesinin gözlem anında yanıtsız olduğunu kaydettik. "
        "SoruPilot, müşteri sorularına yanıt taslağı hazırlayıp satıcı onayına sunar. "
        + CTA[tone]
    )
    db.execute("""INSERT INTO drafts(store_id,message_text) VALUES(?,?)
                ON CONFLICT(store_id) DO UPDATE SET message_text=excluded.message_text,
                created_at=CURRENT_TIMESTAMP,reviewed_at=NULL,review_action=NULL,
                evidence_id=NULL,sample_answer=NULL""", (store_id, message))
    db.execute("UPDATE stores SET status='drafted' WHERE id=?", (store_id,))
    event(db, store_id, "draft_created", {"observed_at": observed, "style": tone})
    return message

def review(db, store_id, action, revision=None):
    if action not in {"approve", "reject"}:
        raise ValueError("Invalid review action")
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT status FROM stores WHERE id=?", (store_id,)).fetchone()
        if not row or row[0] != "drafted":
            raise ValueError("Only pending drafts can be reviewed")
        if revision is not None:
            current = db.execute("SELECT MAX(id) FROM events WHERE store_id=? AND type='draft_created'",
                                 (store_id,)).fetchone()[0]
            if revision != current:
                raise ValueError("Stale review button")
        updated = db.execute("""UPDATE drafts SET review_action=?,reviewed_at=CURRENT_TIMESTAMP
                                WHERE store_id=? AND reviewed_at IS NULL""", (action, store_id))
        if updated.rowcount != 1:
            raise ValueError("No pending draft")
        status = "approved" if action == "approve" else "rejected"
        db.execute("UPDATE stores SET status=? WHERE id=?", (status, store_id))
        event(db, store_id, "draft_reviewed", {"action": action})


def transition(db, store_id, target):
    """Record an operator's manual outcome; does not contact anyone."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT status FROM stores WHERE id=?", (store_id,)).fetchone()
        if not row:
            raise ValueError("Unknown store")
        previous = row[0]
        if previous == target:
            return
        if previous == "do_not_contact":
            raise ValueError("Opt-out cannot be reversed from this CLI")
        if target != "do_not_contact" and target not in NEXT.get(previous, set()):
            raise ValueError(f"Invalid transition: {previous} -> {target}")
        db.execute("UPDATE stores SET status=? WHERE id=?", (target,store_id))
        if target == "do_not_contact":
            db.execute("DELETE FROM drafts WHERE store_id=?", (store_id,))
        event(db, store_id, "manual_transition", {"from":previous,"to":target})


def queue(db):
    return db.execute("""SELECT id,name,score,status,last_scanned_at FROM stores
                        WHERE status IN ('new','drafted','approved')
                        ORDER BY score DESC,id""").fetchall()
