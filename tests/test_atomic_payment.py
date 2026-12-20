import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor

from app.store import Store


class AtomicPaymentTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.store.ensure_store(1)
        self.addCleanup(self.store._db.close)

    def activate(self, charge="charge", owner=1, expiration=0):
        return self.store.activate_payment(charge, owner, 100, "XTR", True, expiration, 1000, 300)

    def test_duplicate_delivery(self):
        self.assertEqual(self.activate(), 1300)
        self.assertIsNone(self.activate())
        self.assertEqual(self.store.store(1)["paid_until"], 1300)
        self.assertEqual(len(self.store.payments(1)), 1)

    def test_concurrent_distinct_charges(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.activate, ["a", "b"]))
        self.assertEqual(sorted(results), [1300, 1600])
        self.assertEqual(self.store.store(1)["paid_until"], 1600)

    def test_older_expiration_does_not_shorten_access(self):
        self.activate("new", expiration=2000)
        self.activate("old", expiration=1500)
        self.assertEqual(self.store.store(1)["paid_until"], 2000)

    def test_missing_owner(self):
        self.assertIsNone(self.activate(owner=2))
        self.assertIsNone(self.store.payment("charge"))

    def test_rollback_and_retry(self):
        self.store._run("CREATE TRIGGER fail_activation BEFORE UPDATE OF paid_until ON stores BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.activate()
        self.assertIsNone(self.store.payment("charge"))
        self.assertEqual(self.store.store(1)["paid_until"], 0)
        self.store._run("DROP TRIGGER fail_activation")
        self.assertEqual(self.activate(), 1300)


if __name__ == "__main__":
    unittest.main()
