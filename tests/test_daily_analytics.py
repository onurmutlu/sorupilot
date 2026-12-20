import time
import unittest

from app.store import Store


class DailyAnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.db = Store(":memory:")
        self.db.ensure_store(10)
        self.db.ensure_store(20)
        self.addCleanup(self.db._db.close)

    def add(self, owner, qid, status, created):
        self.db._run(
            "INSERT INTO questions (id, owner_id, text, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (qid, owner, "test", status, created, created),
        )

    def test_daily_counts_and_tenant_isolation(self):
        now = int(time.time())
        self.add(10, 1, "answered", now - 100)
        self.add(10, 2, "pending", now - 100)
        self.add(20, 3, "answered", now - 100)
        rows = self.db.daily_stats(10, now - 86400, now + 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["questions"], 2)
        self.assertEqual(rows[0]["answered"], 1)
        self.assertEqual(rows[0]["pending"], 1)

    def test_excludes_outside_range(self):
        now = int(time.time())
        self.add(10, 1, "answered", now - 90000)
        self.add(10, 2, "pending", now - 100)
        rows = self.db.daily_stats(10, now - 86400, now + 1)
        self.assertEqual(sum(row["questions"] for row in rows), 1)


if __name__ == "__main__":
    unittest.main()
