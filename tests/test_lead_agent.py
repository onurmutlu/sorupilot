import json
import tempfile
import unittest
from pathlib import Path

from agent.__main__ import connect, score
from agent.discovery import import_snapshot


class LeadAgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "snapshot.json"
        self.db = connect(Path(self.tmp.name) / "db.sqlite")
        self.row = dict(name="Demo", store_url="https://www.trendyol.com/magaza/demo-m-1",
                        observed_at="2025-01-01T00:00:00+00:00", total_questions=10,
                        unanswered_count=5, median_response_hours=24, oldest_unanswered_hours=36)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def load(self, *rows):
        self.path.write_text(json.dumps(rows))
        return import_snapshot(self.db, self.path, score)

    def test_score(self):
        self.assertEqual(score(4,4,48,72), 0)
        self.assertEqual(score(10,10,48,72), 100)
        self.assertEqual(score(10,5,24,36), 50)

    def test_import_idempotent(self):
        self.assertEqual(self.load(self.row), (1,0))
        self.assertEqual(self.load(dict(self.row, store_url=self.row["store_url"]+"?ref=x")), (0,1))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM stores").fetchone()[0],1)

    def test_opt_out(self):
        self.load(self.row)
        self.db.execute("UPDATE stores SET status='do_not_contact'")
        self.db.commit()
        self.assertEqual(self.load(dict(self.row, observed_at="2025-02-01T00:00:00Z")), (0,1))
        self.assertEqual(self.db.execute("SELECT status FROM stores").fetchone()[0], "do_not_contact")

    def test_invalid_rolls_back(self):
        with self.assertRaises(ValueError):
            self.load(self.row, dict(self.row, store_url="https://www.trendyol.com/magaza/other-m-2", unanswered_count=11))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM stores").fetchone()[0],0)

    def test_reject_foreign_url(self):
        with self.assertRaises(ValueError):
            self.load(dict(self.row, store_url="https://example.com/magaza/demo"))
