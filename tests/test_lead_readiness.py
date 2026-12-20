import asyncio
import json
import stat
import tempfile
import unittest
from pathlib import Path
from agent.readiness import readiness
from agent.seller_pilot import create_report
from agent.seller_report import sample


class ReadinessTests(unittest.TestCase):
    def test_config_output_redacted(self):
        env={"LEAD_TRENDYOL_SELLER_ID":"1234567890","LEAD_TRENDYOL_API_KEY":"SECRET123",
             "LEAD_TRENDYOL_API_SECRET":"SECRET456","LEAD_LLM_API_KEY":"SECRET789",
             "BOT_TOKEN":"same-token","LEAD_BOT_TOKEN":"same-token","LEAD_ADMIN_ID":"7"}
        result=readiness(env)
        raw=json.dumps(result)
        for secret in ("1234567890","SECRET123","SECRET456","SECRET789","same-token"):
            self.assertNotIn(secret,raw)
        self.assertEqual(result["network_calls"],0)
        self.assertFalse(result["authenticated"])
        self.assertFalse(result["telegram"]["configured"])
        self.assertTrue(result["seller_audit"]["checks"]["seller_id_format"])

    def test_private_demo_report_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/"report.html"
            result=asyncio.run(create_report(target,demo=True))
            self.assertEqual(result["external_calls"],0)
            self.assertIn("KURGUSAL ÖRNEK",target.read_text())
            self.assertEqual(stat.S_IMODE(target.stat().st_mode)&0o077,0)
            with self.assertRaises(FileExistsError):
                asyncio.run(create_report(target,demo=True))

    def test_live_gate_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/"report.html"
            calls=[]
            async def fail(*args):
                calls.append(args)
                raise ValueError("mock error")
            with self.assertRaises(ValueError):
                asyncio.run(create_report(target,audit=fail))
            self.assertEqual(calls,[])
            with self.assertRaises(ValueError):
                asyncio.run(create_report(target,authorized=True,live=True,audit=fail))
            self.assertEqual(len(calls),1)
            self.assertFalse(target.exists())

    def test_approved_mock_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            async def mock(*args):
                data=sample()
                data.update(source="seller_authorized_trendyol_api",seller_id="SECRET",requests=2)
                return data
            target=Path(tmp)/"report.html"
            result=asyncio.run(create_report(target,authorized=True,live=True,audit=mock))
            self.assertEqual(result["external_calls"],2)
            self.assertNotIn("SECRET",target.read_text())
            self.assertFalse(result["message_sent"])
