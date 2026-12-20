import json
import tempfile
import unittest
from pathlib import Path

from agent.__main__ import connect, score
from agent.discovery import import_snapshot
from agent import crm


class CRMTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = connect(Path(self.tmp.name)/"db.sqlite")
        self.snapshot = Path(self.tmp.name)/"s.json"
        self.row = dict(name="Demo",store_url="https://www.trendyol.com/magaza/demo-m-1",
                        observed_at="2025-01-01T00:00:00Z",total_questions=10,unanswered_count=5)
        self.import_row(self.row)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def import_row(self, row):
        self.snapshot.write_text(json.dumps([row]))
        return import_snapshot(self.db,self.snapshot,score)

    def status(self):
        return self.db.execute("SELECT status FROM stores WHERE id=1").fetchone()[0]

    def test_funnel(self):
        self.assertIn("10 sorunun 5", crm.draft(self.db,1))
        self.assertEqual(self.status(),"drafted")
        crm.review(self.db,1,"approve")
        for status in ("contacted","replied","trial","customer"):
            crm.transition(self.db,1,status)
            self.assertEqual(self.status(),status)

    def test_no_contact_before_approval(self):
        crm.draft(self.db,1)
        with self.assertRaises(ValueError):
            crm.transition(self.db,1,"contacted")

    def test_new_snapshot_invalidates_approval(self):
        crm.draft(self.db,1)
        crm.review(self.db,1,"approve")
        self.import_row(dict(self.row, observed_at="2025-02-01T00:00:00Z"))
        self.assertEqual(self.status(),"new")
        with self.assertRaises(ValueError):
            crm.transition(self.db,1,"contacted")

    def test_opt_out(self):
        crm.draft(self.db,1)
        crm.transition(self.db,1,"do_not_contact")
        self.assertEqual(crm.queue(self.db),[])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0],0)
        with self.assertRaises(ValueError):
            crm.draft(self.db,1)
        with self.assertRaises(ValueError):
            crm.transition(self.db,1,"contacted")

    def test_reject(self):
        crm.draft(self.db,1)
        crm.review(self.db,1,"reject")
        self.assertEqual(self.status(),"rejected")
        self.assertEqual(crm.queue(self.db),[])
