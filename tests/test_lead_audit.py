import json
import tempfile
import unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path

from agent.__main__ import connect,score
from agent.audit import import_audit
from agent.discovery import import_rows
from agent.crm import transition
from agent.pipeline import daily


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=connect(Path(self.tmp.name)/"db.sqlite")
        self.file=Path(self.tmp.name)/"audit.json"
        self.now=datetime.now(timezone.utc)
        self.payload={"name":"Synthetic demo","store_url":"https://www.trendyol.com/magaza/demo-m-123",
                      "observed_at":(self.now-timedelta(minutes=1)).isoformat(),"complete_for_scope":True,
                      "questions":[{"id":i,"status":"WAITING_FOR_ANSWER" if i<6 else "ANSWERED",
                                    "text":"DO NOT STORE"} for i in range(10)]}

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def run_import(self, authorized=True):
        self.file.write_text(json.dumps(self.payload))
        return import_audit(self.db,self.file,score,authorized)

    def test_audit_and_daily(self):
        self.assertEqual(self.run_import(),(1,0))
        self.assertEqual(self.db.execute("SELECT total_questions,unanswered_count FROM stores").fetchone(),(10,6))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM evidence").fetchone()[0],0)
        self.assertNotIn("DO NOT STORE"," ".join(self.db.iterdump()))
        self.assertEqual(daily(self.db,now=self.now)["prepared"],[1])

    def test_requires_permission_and_complete_scope(self):
        with self.assertRaises(ValueError):
            self.run_import(False)
        self.payload["complete_for_scope"]=False
        with self.assertRaises(ValueError):
            self.run_import()

    def test_duplicate_question(self):
        self.payload["questions"].append(self.payload["questions"][0])
        with self.assertRaises(ValueError):
            self.run_import()

    def test_slug_alias_honors_optout(self):
        self.run_import()
        transition(self.db,1,"do_not_contact")
        self.payload["store_url"]="https://www.trendyol.com/magaza/renamed-m-123"
        self.payload["observed_at"]=self.now.isoformat()
        self.assertEqual(self.run_import(),(0,1))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM stores").fetchone()[0],1)

    def test_duplicate_alias_in_file(self):
        row={"name":"Demo","store_url":self.payload["store_url"],"observed_at":self.now.isoformat(),
             "total_questions":10,"unanswered_count":5}
        with self.assertRaises(ValueError):
            import_rows(self.db,[row,dict(row,store_url="https://www.trendyol.com/magaza/new-m-123")],score)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM stores").fetchone()[0],0)
