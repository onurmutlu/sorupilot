"""Offline lead-agent core. No network or outreach side effects."""
import argparse
import csv
import sqlite3
import sys
from pathlib import Path

STATUSES = ("new", "drafted", "approved", "contacted", "replied", "trial", "customer", "rejected", "do_not_contact")
SCHEMA = """
CREATE TABLE IF NOT EXISTS stores(
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, store_url TEXT NOT NULL UNIQUE,
 category TEXT, first_seen_at TEXT DEFAULT CURRENT_TIMESTAMP,
 last_scanned_at TEXT, score REAL DEFAULT 0, total_questions INTEGER DEFAULT 0,
 unanswered_count INTEGER DEFAULT 0, median_response_hours REAL,
 oldest_unanswered_hours REAL, status TEXT DEFAULT 'new', notes TEXT
);
CREATE TABLE IF NOT EXISTS evidence(
 id INTEGER PRIMARY KEY, store_id INTEGER NOT NULL REFERENCES stores(id),
 product_name TEXT, product_url TEXT, question_text TEXT,
 question_at TEXT, answered INTEGER, answered_at TEXT
);
CREATE TABLE IF NOT EXISTS drafts(
 id INTEGER PRIMARY KEY, store_id INTEGER NOT NULL UNIQUE REFERENCES stores(id),
 evidence_id INTEGER REFERENCES evidence(id), sample_answer TEXT, message_text TEXT,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, reviewed_at TEXT, review_action TEXT
);
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY, store_id INTEGER REFERENCES stores(id),
 type TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP, payload TEXT
);
"""
def score(total, unanswered, median_hours=0, oldest_hours=0):
    if total < 5:
        return 0
    return round(100 * (0.6 * min(1, max(0, unanswered / total))
                        + 0.25 * min(1, max(0, (median_hours or 0) / 48))
                        + 0.15 * min(1, max(0, (oldest_hours or 0) / 72))), 2)

def connect(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)
    return db

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="data/lead-agent.sqlite3")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "stats", "scan", "queue"):
        sub.add_parser(name)
    sub.add_parser("draft").add_argument("store_id", type=int)
    review = sub.add_parser("review")
    review.add_argument("store_id", type=int)
    review.add_argument("action", choices=["approve","reject"])
    status = sub.add_parser("status")
    status.add_argument("store_id", type=int)
    status.add_argument("target", choices=STATUSES)
    sub.add_parser("import").add_argument("path")
    sub.add_parser("export").add_argument("--format", choices=["csv"], default="csv")
    args = parser.parse_args()
    if args.command == "scan":
        parser.exit(2, "Disabled: live adapters are not implemented or authorized.\n")
    with connect(args.db) as db:
        if args.command == "init":
            print("Lead database initialized")
        elif args.command == "import":
            from .discovery import import_snapshot
            imported, skipped = import_snapshot(db, args.path, score)
            print(f"Imported: {imported}, skipped: {skipped}")
        elif args.command in ("draft","review","status","queue"):
            from . import crm
            try:
                if args.command == "draft":
                    print(crm.draft(db, args.store_id))
                elif args.command == "review":
                    crm.review(db, args.store_id, args.action)
                    print("Review recorded; no message sent")
                elif args.command == "status":
                    crm.transition(db, args.store_id, args.target)
                    print("Outcome recorded; no message sent")
                else:
                    for row in crm.queue(db):
                        print(*row, sep=" | ")
            except ValueError as exc:
                parser.exit(2, str(exc) + "\n")
        elif args.command == "stats":
            for status, count in db.execute("SELECT status, COUNT(*) FROM stores WHERE status != 'do_not_contact' GROUP BY status"):
                print(f"{status}: {count}")
        elif args.command == "export":
            rows = db.execute("SELECT name, store_url, category, score, status FROM stores WHERE status != 'do_not_contact'")
            writer = csv.writer(sys.stdout)
            writer.writerow([c[0] for c in rows.description])
            def safe_cell(value):
                if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
                    return "'" + value
                return value
            writer.writerows(tuple(safe_cell(value) for value in row) for row in rows)

if __name__ == "__main__":
    main()

