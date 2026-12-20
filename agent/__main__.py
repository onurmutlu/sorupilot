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
    sub.add_parser("daily").add_argument("--limit", type=int, default=15)
    sub.add_parser("handoff")
    sub.add_parser("dashboard").add_argument("--port",type=int,default=8765)
    sub.add_parser("draft").add_argument("store_id", type=int)
    ai = sub.add_parser("ai-draft")
    ai.add_argument("store_id", type=int)
    ai.add_argument("--allow-paid", action="store_true")
    notify = sub.add_parser("telegram-notify")
    notify.add_argument("store_id", type=int)
    notify.add_argument("--allow-live", action="store_true")
    sub.add_parser("telegram-poll").add_argument("--allow-live", action="store_true")
    review = sub.add_parser("review")
    review.add_argument("store_id", type=int)
    review.add_argument("action", choices=["approve","reject"])
    status = sub.add_parser("status")
    status.add_argument("store_id", type=int)
    status.add_argument("target", choices=STATUSES)
    sub.add_parser("import").add_argument("path")
    sub.add_parser("doctor")
    seller_pilot=sub.add_parser("seller-pilot")
    seller_pilot.add_argument("--output",required=True)
    seller_pilot.add_argument("--demo",action="store_true")
    seller_pilot.add_argument("--days",type=int,default=7)
    seller_pilot.add_argument("--seller-authorized",action="store_true")
    seller_pilot.add_argument("--allow-live",action="store_true")
    seller_report=sub.add_parser("seller-report")
    report_source=seller_report.add_mutually_exclusive_group(required=True)
    report_source.add_argument("--demo",action="store_true")
    report_source.add_argument("--input")
    seller_audit=sub.add_parser("seller-audit")
    seller_audit.add_argument("--days",type=int,default=7)
    seller_audit.add_argument("--seller-authorized",action="store_true")
    seller_audit.add_argument("--allow-live",action="store_true")
    audit=sub.add_parser("audit-import")
    audit.add_argument("path")
    audit.add_argument("--seller-authorized",action="store_true")
    sub.add_parser("export").add_argument("--format", choices=["csv"], default="csv")
    args = parser.parse_args()
    if args.command == "scan":
        parser.exit(2, "Disabled: live adapters are not implemented or authorized.\n")
    if args.command == "doctor":
        import json
        from .readiness import readiness
        print(json.dumps(readiness(),indent=2))
        return
    if args.command == "seller-pilot":
        import asyncio,json
        from .seller_pilot import create_report
        try:
            result=asyncio.run(create_report(args.output,demo=args.demo,days=args.days,
                        authorized=args.seller_authorized,live=args.allow_live))
            print(json.dumps(result,indent=2))
        except (OSError,ValueError,KeyError,TypeError):
            parser.exit(2,"Report failed: check output path, authorization, and audit configuration\n")
        return
    if args.command == "seller-report":
        from .seller_report import report, sample, from_file
        try:
            print(report(sample()) if args.demo else from_file(args.input))
        except (OSError, ValueError, TypeError, KeyError):
            parser.exit(2,"Invalid audit report input\n")
        return
    if args.command == "seller-audit":
        import asyncio,json
        from .seller_audit import run,AuditError
        try:
            result=asyncio.run(run(args.days,args.seller_authorized,args.allow_live))
            print(json.dumps(result,ensure_ascii=False,indent=2))
        except AuditError as exc:
            parser.exit(2,str(exc)+"\n")
        return
    if args.command == "dashboard":
        from .dashboard import serve
        serve(args.db,args.port)
        return
    with connect(args.db) as db:
        if args.command == "init":
            print("Lead database initialized")
        elif args.command == "audit-import":
            from .audit import import_audit
            try:
                imported,skipped=import_audit(db,args.path,score,args.seller_authorized)
                print(f"Imported: {imported}, skipped: {skipped}")
            except (ValueError,KeyError,TypeError) as exc:
                parser.exit(2,"Invalid or unauthorized audit export\n")
        elif args.command == "import":
            from .discovery import import_snapshot
            imported, skipped = import_snapshot(db, args.path, score)
            print(f"Imported: {imported}, skipped: {skipped}")
        elif args.command in ("daily","handoff"):
            import json
            from .pipeline import daily,handoff
            try:
                result = daily(db,args.limit) if args.command == "daily" else handoff(db)
                print(json.dumps(result,ensure_ascii=False,indent=2))
            except ValueError as exc:
                parser.exit(2,str(exc)+"\n")
        elif args.command in ("ai-draft","telegram-notify","telegram-poll"):
            import asyncio
            try:
                if args.command == "ai-draft":
                    from .providers import run_ai
                    print(asyncio.run(run_ai(db,args.store_id,args.allow_paid)))
                else:
                    from .operator import telegram
                    mode = "notify" if args.command == "telegram-notify" else "poll"
                    print(asyncio.run(telegram(db,mode,getattr(args,"store_id",None),args.allow_live)))
            except ValueError as exc:
                parser.exit(2,str(exc)+"\n")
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

