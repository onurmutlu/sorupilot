import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent.__main__ import connect
from agent.pipeline import daily,handoff,stable_id
from agent.crm import transition


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=connect(Path(self.tmp.name)/"db.sqlite")
        self.now=datetime.now(timezone.utc)
        self.add(20)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def add(self, n, age=0, score=80):
        base=self.db.execute("SELECT COUNT(*) FROM stores").fetchone()[0]
        for i in range(base,base+n):
            self.db.execute("""INSERT INTO stores(name,store_url,total_questions,
              unanswered_count,score,last_scanned_at) VALUES(?,?,?,?,?,?)""",
              (f"Demo {i}",f"https://www.trendyol.com/magaza/demo-{i}",10,5,score,
               (self.now-timedelta(days=age)).isoformat()))
        self.db.commit()

    def test_daily_cap_and_replay(self):
        self.assertEqual(len(daily(self.db,now=self.now)["prepared"]),15)
        self.assertEqual(daily(self.db,now=self.now)["prepared"],[])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0],15)

    def test_rank_freshness_and_suppression(self):
        self.add(1,age=8,score=100)
        self.add(1,score=100)
        transition(self.db,1,"do_not_contact")
        result=daily(self.db,limit=2,now=self.now)
        self.assertEqual(result["prepared"],[22,2])

    def test_export_suppression(self):
        url=self.db.execute("SELECT store_url FROM stores WHERE id=1").fetchone()[0]
        transition(self.db,1,"do_not_contact")
        result=handoff(self.db)
        self.assertEqual(result["schema_version"],1)
        self.assertEqual(len(result["leads"]),19)
        self.assertEqual(result["suppression"],[{"lead_id":stable_id(url),"status":"do_not_contact"}])

    def test_limit_validation(self):
        with self.assertRaises(ValueError):
            daily(self.db,limit=16)
