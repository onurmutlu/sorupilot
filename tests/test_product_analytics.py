import time
import unittest

from app.store import Store


class ProductAnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.db = Store(":memory:")
        self.db.ensure_store(1)
        self.db.ensure_store(2)
        self.addCleanup(self.db._db.close)

    def add(self, owner, qid, product, status):
        now = int(time.time())
        self.db._run(
            "INSERT INTO questions (id, owner_id, text, product_name, status, created_at, updated_at) "
            "VALUES (?, ?, 'question', ?, ?, ?, ?)",
            (qid, owner, product, status, now, now),
        )

    def test_product_rank_and_counts(self):
        self.add(1, 1, "Ayakkabı", "answered")
        self.add(1, 2, "Ayakkabı", "pending")
        self.add(1, 3, "Çanta", "pending")
        self.add(2, 4, "Ayakkabı", "answered")
        rows = self.db.product_stats(1, int(time.time()) - 3600)
        self.assertEqual(rows[0]["product"], "Ayakkabı")
        self.assertEqual(rows[0]["questions"], 2)
        self.assertEqual(rows[0]["answered"], 1)
        self.assertEqual(rows[0]["pending"], 1)
        self.assertEqual(sum(row["questions"] for row in rows), 3)


if __name__ == "__main__":
    unittest.main()
