import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from agent.__main__ import connect
from agent.crm import draft
from agent.operator import preview, apply_callback, telegram
from agent.providers import ai_draft, run_ai


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = connect(Path(self.tmp.name)/"db.sqlite")
        self.db.execute("""INSERT INTO stores(name,store_url,total_questions,unanswered_count,last_scanned_at)
                        VALUES('demo','https://www.trendyol.com/magaza/demo',10,5,'2025-01-01')""")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_ai_mock(self):
        async def mock(system,messages):
            self.assertEqual(json.loads(messages[0]["content"]),{"total_questions":10,"unanswered_count":5})
            return '{"style":"trial"}'
        self.assertIn("deneme süreci",asyncio.run(ai_draft(self.db,1,mock)))

    def test_invalid_ai(self):
        async def mock(*args):
            return '{"style":"invent"}'
        with self.assertRaises(ValueError):
            asyncio.run(ai_draft(self.db,1,mock))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0],0)

    def test_live_disabled(self):
        with self.assertRaises(ValueError):
            asyncio.run(run_ai(self.db,1))
        with self.assertRaises(ValueError):
            asyncio.run(telegram(self.db,"notify",1))

    def test_operator_only_and_replay(self):
        draft(self.db,1)
        data=preview(self.db,1)["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        callback={"from":{"id":2},"message":{"chat":{"id":2,"type":"private"}},"data":data}
        self.assertEqual(apply_callback(self.db,callback,7),"Yetkisiz")
        callback.update({"from":{"id":7},"message":{"chat":{"id":7,"type":"private"}}})
        self.assertIn("Kaydedildi",apply_callback(self.db,callback,7))
        self.assertIn("Geçersiz",apply_callback(self.db,callback,7))

    def test_old_revision(self):
        draft(self.db,1)
        data=preview(self.db,1)["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        self.db.execute("UPDATE stores SET status='new'")
        self.db.commit()
        draft(self.db,1)
        callback={"from":{"id":7},"message":{"chat":{"id":7,"type":"private"}},"data":data}
        self.assertIn("eski",apply_callback(self.db,callback,7))
