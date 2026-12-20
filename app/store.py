"""SQLite storage: stores (one per Telegram owner) and the questions we handled."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS stores (
    owner_id        INTEGER PRIMARY KEY,          -- Telegram user id (also the private chat id)
    owner_name      TEXT NOT NULL DEFAULT '',
    store_name      TEXT NOT NULL DEFAULT '',
    seller_id       TEXT NOT NULL DEFAULT '',
    api_key_enc     TEXT NOT NULL DEFAULT '',
    api_secret_enc  TEXT NOT NULL DEFAULT '',
    mode            TEXT NOT NULL DEFAULT 'approve',  -- approve | auto
    rules           TEXT NOT NULL DEFAULT '',     -- shipping, returns, warranty... written by the seller
    tone            TEXT NOT NULL DEFAULT '',
    signature       TEXT NOT NULL DEFAULT '',
    active          INTEGER NOT NULL DEFAULT 0,
    chat_ready      INTEGER NOT NULL DEFAULT 0,   -- owner pressed /start, so the bot may message them
    trial_until     INTEGER NOT NULL DEFAULT 0,
    paid_until      INTEGER NOT NULL DEFAULT 0,
    expiry_notified INTEGER NOT NULL DEFAULT 0,
    last_poll       INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT NOT NULL DEFAULT '',
    created_at      INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS questions (
    id              INTEGER NOT NULL,             -- Trendyol question id
    owner_id        INTEGER NOT NULL,
    text            TEXT NOT NULL,
    product_name    TEXT NOT NULL DEFAULT '',
    product_main_id TEXT NOT NULL DEFAULT '',
    web_url         TEXT NOT NULL DEFAULT '',
    asked_at        INTEGER NOT NULL DEFAULT 0,
    draft           TEXT NOT NULL DEFAULT '',
    confident       INTEGER NOT NULL DEFAULT 0,
    note            TEXT NOT NULL DEFAULT '',     -- why it needs the seller
    status          TEXT NOT NULL,
    final_answer    TEXT NOT NULL DEFAULT '',
    tg_message_id   INTEGER NOT NULL DEFAULT 0,
    error           TEXT NOT NULL DEFAULT '',
    created_at      INTEGER NOT NULL,
    updated_at      INTEGER NOT NULL,
    PRIMARY KEY (owner_id, id)
);
CREATE TABLE IF NOT EXISTS payments (
    charge_id       TEXT PRIMARY KEY,             -- telegram_payment_charge_id (idempotency key)
    owner_id        INTEGER NOT NULL,
    amount          INTEGER NOT NULL,
    currency        TEXT NOT NULL,
    recurring       INTEGER NOT NULL DEFAULT 0,
    paid_until      INTEGER NOT NULL DEFAULT 0,
    refunded        INTEGER NOT NULL DEFAULT 0,
    created_at      INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_usage (
    owner_id INTEGER NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ai_usage_owner_time ON ai_usage(owner_id, created_at);
CREATE TABLE IF NOT EXISTS knowledge_entries (
    owner_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    facts TEXT NOT NULL,
    PRIMARY KEY (owner_id, title)
);
CREATE TABLE IF NOT EXISTS reply_templates (
    owner_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    answer TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (owner_id, title)
);
CREATE TABLE IF NOT EXISTS edits (
    owner_id        INTEGER PRIMARY KEY,          -- the question this owner is rewriting right now
    question_id     INTEGER NOT NULL,
    created_at      INTEGER NOT NULL
);
"""

EDITABLE = ("store_name", "mode", "rules", "tone", "signature")

# Columns added after the first release: (table, column, definition). Applied on start, idempotent.
MIGRATIONS = [
    ("stores", "tried", "INTEGER NOT NULL DEFAULT 0"),   # used the playground at least once (onboarding)
    ("questions", "trendyol_answer_id", "TEXT NOT NULL DEFAULT ''"),
    ("questions", "submission_seller_id", "TEXT NOT NULL DEFAULT ''"),
    ("questions", "publication_checked_at", "INTEGER NOT NULL DEFAULT 0"),
]


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)
            for table, column, definition in MIGRATIONS:
                have = {r["name"] for r in self._db.execute(f"PRAGMA table_info({table})")}
                if column not in have:
                    self._db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def _one(self, sql: str, args=()) -> dict | None:
        with self._lock:
            row = self._db.execute(sql, args).fetchone()
        return dict(row) if row else None

    def _all(self, sql: str, args=()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def _run(self, sql: str, args=()) -> int:
        with self._lock:
            return self._db.execute(sql, args).rowcount

    # stores
    def ensure_store(self, owner_id: int, name: str = "") -> tuple[dict, bool]:
        created = self._run("INSERT OR IGNORE INTO stores (owner_id, owner_name, created_at) VALUES (?, ?, ?)",
                            (owner_id, name[:64], int(time.time()))) > 0
        if name and not created:
            self._run("UPDATE stores SET owner_name = ? WHERE owner_id = ?", (name[:64], owner_id))
        return self.store(owner_id), created

    def store(self, owner_id: int) -> dict | None:
        return self._one("SELECT * FROM stores WHERE owner_id = ?", (owner_id,))

    def stores(self) -> list[dict]:
        return self._all("SELECT * FROM stores ORDER BY created_at")

    def admin_metrics(self, now: int) -> dict:
        accounts = self._one("SELECT COUNT(*) AS total, COUNT(CASE WHEN seller_id != '' THEN 1 END) AS connected, COUNT(CASE WHEN active=1 AND seller_id != '' AND MAX(trial_until, paid_until)>? THEN 1 END) AS active, COUNT(CASE WHEN paid_until>? THEN 1 END) AS paid, COUNT(CASE WHEN trial_until>? AND paid_until<=? THEN 1 END) AS trial FROM stores", (now, now, now, now))
        payments = self._all("SELECT currency, SUM(amount) AS gross, SUM(CASE WHEN refunded=1 THEN amount ELSE 0 END) AS refunded FROM payments WHERE created_at>=? GROUP BY currency", (now-30*86400,))
        questions = self._all("SELECT status, COUNT(*) AS count FROM questions WHERE created_at>=? GROUP BY status", (now-30*86400,))
        return {"accounts": accounts, "payments": payments, "questions": questions, "period_days": 30}

    def pollable(self, now: int) -> list[dict]:
        return self._all("SELECT * FROM stores WHERE active = 1 AND seller_id != '' "
                         "AND (trial_until > ? OR paid_until > ?)", (now, now))

    def expired(self, now: int) -> list[dict]:
        return self._all("SELECT * FROM stores WHERE active = 1 AND seller_id != '' AND expiry_notified = 0 "
                         "AND trial_until <= ? AND paid_until <= ?", (now, now))

    def update_store(self, owner_id: int, **fields) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        self._run(f"UPDATE stores SET {cols} WHERE owner_id = ?", (*fields.values(), owner_id))

    def update_settings(self, owner_id: int, values: dict) -> None:
        self.update_store(owner_id, **{k: v for k, v in values.items() if k in EDITABLE})

    def seller_taken(self, seller_id: str, owner_id: int) -> bool:
        return self._one("SELECT 1 FROM stores WHERE seller_id = ? AND owner_id != ?", (seller_id, owner_id)) is not None

    def record_ai_usage(self, owner_id, provider, model, input_tokens, output_tokens):
        self._run("INSERT INTO ai_usage VALUES (?, ?, ?, ?, ?, ?)", (owner_id, provider, model, input_tokens, output_tokens, int(time.time())))

    def ai_usage(self, owner_id, since):
        return self._all("SELECT provider, model, COUNT(*) AS calls, COUNT(CASE WHEN input_tokens IS NOT NULL AND output_tokens IS NOT NULL THEN 1 END) AS measured_calls, SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens FROM ai_usage WHERE owner_id=? AND created_at>=? GROUP BY provider, model", (owner_id, since))

    def knowledge_entries(self, owner_id: int) -> list[dict]:
        return self._all("SELECT title, facts FROM knowledge_entries WHERE owner_id = ? ORDER BY title", (owner_id,))

    def save_knowledge(self, owner_id: int, title: str, facts: str) -> bool:
        with self._lock:
            existing = self._db.execute("SELECT 1 FROM knowledge_entries WHERE owner_id=? AND title=?", (owner_id, title)).fetchone()
            count = self._db.execute("SELECT COUNT(*) FROM knowledge_entries WHERE owner_id=?", (owner_id,)).fetchone()[0]
            if not existing and count >= 100:
                return False
            self._db.execute("INSERT INTO knowledge_entries VALUES (?, ?, ?) ON CONFLICT(owner_id,title) DO UPDATE SET facts=excluded.facts", (owner_id,title,facts))
            return True

    def delete_knowledge(self, owner_id: int, title: str) -> bool:
        return self._run("DELETE FROM knowledge_entries WHERE owner_id=? AND title=?", (owner_id,title)) > 0

    def reply_templates(self, owner_id: int) -> list[dict]:
        return self._all("SELECT title, answer, updated_at FROM reply_templates WHERE owner_id = ? ORDER BY title", (owner_id,))

    def save_reply_template(self, owner_id: int, title: str, answer: str) -> bool:
        with self._lock:
            existing = self._db.execute("SELECT 1 FROM reply_templates WHERE owner_id = ? AND title = ?", (owner_id, title)).fetchone()
            count = self._db.execute("SELECT COUNT(*) FROM reply_templates WHERE owner_id = ?", (owner_id,)).fetchone()[0]
            if not existing and count >= 100:
                return False
            self._db.execute("INSERT INTO reply_templates VALUES (?, ?, ?, ?) ON CONFLICT(owner_id, title) DO UPDATE SET answer=excluded.answer, updated_at=excluded.updated_at", (owner_id, title, answer, int(time.time())))
            return True

    def delete_reply_template(self, owner_id: int, title: str) -> bool:
        return self._run("DELETE FROM reply_templates WHERE owner_id = ? AND title = ?", (owner_id, title)) > 0

    # questions
    def question(self, owner_id: int, question_id: int) -> dict | None:
        return self._one("SELECT * FROM questions WHERE owner_id = ? AND id = ?", (owner_id, question_id))

    def known_ids(self, owner_id: int, ids: list[int]) -> set[int]:
        if not ids:
            return set()
        marks = ",".join("?" * len(ids))
        rows = self._all(f"SELECT id FROM questions WHERE owner_id = ? AND id IN ({marks})", (owner_id, *ids))
        return {r["id"] for r in rows}

    def add_question(self, owner_id: int, q: dict, draft: str, confident: bool, note: str, status: str) -> None:
        now = int(time.time())
        self._run("INSERT OR IGNORE INTO questions (id, owner_id, text, product_name, product_main_id, web_url, "
                  "asked_at, draft, confident, note, status, created_at, updated_at) "
                  "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (q["id"], owner_id, q["text"][:2000], q["product_name"][:300], q["product_main_id"][:100],
                   q["web_url"][:500], q["created_at"] // 1000 if q["created_at"] > 10**11 else q["created_at"],
                   draft, int(confident), note[:300], status, now, now))

    def update_question(self, owner_id: int, question_id: int, **fields) -> None:
        fields["updated_at"] = int(time.time())
        cols = ", ".join(f"{k} = ?" for k in fields)
        self._run(f"UPDATE questions SET {cols} WHERE owner_id = ? AND id = ?", (*fields.values(), owner_id, question_id))

    def claim(self, owner_id: int, question_id: int, new_status: str) -> bool:
        """Atomically move a pending question to new_status; False if someone else got there first."""
        return self._run("UPDATE questions SET status = ?, updated_at = ? WHERE owner_id = ? AND id = ? "
                         "AND status = 'pending'", (new_status, int(time.time()), owner_id, question_id)) > 0

    def submitted_questions(self, owner_id: int, seller_id: str, limit: int) -> list[dict]:
        return self._all(
            "SELECT * FROM questions WHERE owner_id = ? AND submission_seller_id = ? "
            "AND status IN ('submitted', 'submitted_auto') ORDER BY publication_checked_at, id LIMIT ?",
            (owner_id, seller_id, limit))

    def reconcile_submission(self, q: dict, **fields) -> bool:
        fields["updated_at"] = int(time.time())
        cols = ", ".join(f"{k} = ?" for k in fields)
        return self._run(
            f"UPDATE questions SET {cols} WHERE owner_id = ? AND id = ? AND status = ? "
            "AND submission_seller_id = ? AND trendyol_answer_id = ?",
            (*fields.values(), q["owner_id"], q["id"], q["status"], q["submission_seller_id"],
             q["trendyol_answer_id"])) > 0

    def recent_questions(self, owner_id: int, limit: int = 30) -> list[dict]:
        return self._all("SELECT * FROM questions WHERE owner_id = ? ORDER BY created_at DESC LIMIT ?",
                         (owner_id, limit))

    def style_examples(self, owner_id: int, limit: int = 4) -> list[dict]:
        return self._all("SELECT text, final_answer FROM questions WHERE owner_id = ? "
                         "AND status IN ('answered', 'auto_answered') AND final_answer != '' "
                         "ORDER BY updated_at DESC LIMIT ?", (owner_id, limit))

    def stats(self, owner_id: int, since: int) -> dict:
        rows = self._all("SELECT CASE WHEN status IN ('answered', 'auto_answered') AND trendyol_answer_id = '' "
                         "THEN 'legacy_answered' ELSE status END AS counted_status, COUNT(*) AS n "
                         "FROM questions WHERE owner_id = ? AND created_at >= ? GROUP BY counted_status",
                         (owner_id, since))
        return {r["counted_status"]: r["n"] for r in rows}

    def intent_questions(self, owner_id: int, since: int, limit: int = 5001) -> list[dict]:
        return self._all("SELECT text FROM questions WHERE owner_id = ? AND created_at >= ? ORDER BY created_at DESC, id DESC LIMIT ?", (owner_id, since, limit))

    def product_stats(self, owner_id: int, since: int, limit: int = 20) -> list[dict]:
        """Product-level question volume and outcomes, scoped to one seller."""
        return self._all(
            "SELECT COALESCE(NULLIF(product_name, ''), 'Ürün belirtilmemiş') AS product, "
            "COUNT(*) AS questions, "
            "SUM(CASE WHEN status IN ('answered', 'auto_answered') THEN 1 ELSE 0 END) AS answered, "
            "SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending "
            "FROM questions WHERE owner_id = ? AND created_at >= ? "
            "GROUP BY COALESCE(NULLIF(product_name, ''), 'Ürün belirtilmemiş') "
            "ORDER BY questions DESC LIMIT ?", (owner_id, since, limit))

    def daily_stats(self, owner_id: int, since: int, until: int) -> list[dict]:
        """Daily question and answer counts for one tenant only."""
        return self._all(
            "SELECT date(created_at, 'unixepoch') AS day, COUNT(*) AS questions, "
            "SUM(CASE WHEN status IN ('answered', 'auto_answered') THEN 1 ELSE 0 END) AS answered, "
            "SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending, "
            "SUM(CASE WHEN status IN ('error', 'failed') THEN 1 ELSE 0 END) AS failed "
            "FROM questions WHERE owner_id = ? AND created_at >= ? AND created_at < ? "
            "GROUP BY date(created_at, 'unixepoch') ORDER BY day",
            (owner_id, since, until))

    def prune(self, before: int) -> int:
        """Delete questions older than `before`, whatever their status (privacy policy: at most 12 months).

        Unanswered (pending) rows are included: a seller who never acts on them must not keep customer
        text past the promised limit. If Trendyol still lists such a question, the next poll treats it as new."""
        return self._run("DELETE FROM questions WHERE created_at < ?", (before,))

    # payments
    def add_payment(self, charge_id: str, owner_id: int, amount: int, currency: str, recurring: bool,
                    paid_until: int) -> bool:
        """Record a payment once; False if this charge was already recorded (Telegram may redeliver)."""
        return self._run("INSERT OR IGNORE INTO payments (charge_id, owner_id, amount, currency, recurring, "
                         "paid_until, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (charge_id, owner_id, amount, currency, int(recurring), paid_until, int(time.time()))) > 0

    def activate_payment(self, charge_id: str, owner_id: int, amount: int, currency: str,
                         recurring: bool, expiration: int, now: int, period: int) -> int | None:
        """Atomically record a charge and extend access; duplicate charges do nothing."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                store = self._db.execute("SELECT paid_until FROM stores WHERE owner_id = ?", (owner_id,)).fetchone()
                if store is None or self._db.execute("SELECT 1 FROM payments WHERE charge_id = ?", (charge_id,)).fetchone():
                    self._db.execute("ROLLBACK")
                    return None
                until = expiration or max(now, store["paid_until"]) + period
                self._db.execute("INSERT INTO payments (charge_id, owner_id, amount, currency, recurring, paid_until, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                 (charge_id, owner_id, amount, currency, int(recurring), until, now))
                self._db.execute("UPDATE stores SET paid_until = MAX(paid_until, ?), expiry_notified = 0 WHERE owner_id = ?", (until, owner_id))
                self._db.execute("COMMIT")
                return until
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def payment(self, charge_id: str) -> dict | None:
        return self._one("SELECT * FROM payments WHERE charge_id = ?", (charge_id,))

    def payments(self, owner_id: int, limit: int = 12) -> list[dict]:
        return self._all("SELECT * FROM payments WHERE owner_id = ? ORDER BY created_at DESC LIMIT ?",
                         (owner_id, limit))

    def active_subscription(self, owner_id: int, now: int) -> dict | None:
        """The latest recurring Stars payment that still covers `now` and was not refunded, if any."""
        return self._one("SELECT * FROM payments WHERE owner_id = ? AND recurring = 1 AND refunded = 0 "
                         "AND paid_until > ? ORDER BY paid_until DESC LIMIT 1", (owner_id, now))

    def covered_until(self, owner_id: int) -> int:
        """End date of the furthest-reaching payment that was not refunded (0 if none)."""
        row = self._one("SELECT MAX(paid_until) AS until FROM payments WHERE owner_id = ? AND refunded = 0",
                        (owner_id,))
        return int(row["until"] or 0) if row else 0

    def mark_refunded(self, charge_id: str) -> None:
        self._run("UPDATE payments SET refunded = 1 WHERE charge_id = ?", (charge_id,))

    def revenue(self, since: int) -> dict:
        rows = self._all("SELECT currency, SUM(amount) AS total, COUNT(*) AS n FROM payments "
                         "WHERE refunded = 0 AND created_at >= ? GROUP BY currency", (since,))
        return {r["currency"]: (r["total"], r["n"]) for r in rows}

    # edits in progress
    def start_edit(self, owner_id: int, question_id: int) -> None:
        self._run("INSERT OR REPLACE INTO edits (owner_id, question_id, created_at) VALUES (?, ?, ?)",
                  (owner_id, question_id, int(time.time())))

    def pop_edit(self, owner_id: int, max_age: int = 3600) -> int | None:
        row = self._one("SELECT * FROM edits WHERE owner_id = ?", (owner_id,))
        self._run("DELETE FROM edits WHERE owner_id = ?", (owner_id,))
        if row and time.time() - row["created_at"] <= max_age:
            return row["question_id"]
        return None

    def has_edit(self, owner_id: int) -> bool:
        return self._one("SELECT 1 FROM edits WHERE owner_id = ?", (owner_id,)) is not None
