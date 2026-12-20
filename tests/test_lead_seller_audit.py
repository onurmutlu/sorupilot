import asyncio
import json
import unittest
from datetime import datetime,timezone

from agent.seller_audit import collect,run,AuditError


class SellerAuditTests(unittest.TestCase):
    def test_explicit_filtered_totals_only(self):
        calls=[]
        async def fetch(path,params):
            calls.append((path,params))
            n=6 if params["status"]=="WAITING_FOR_ANSWER" else 4
            return {"totalElements":n,"content":[{"status":params["status"],"text":"PRIVATE TEXT","customerId":1}]}
        report=asyncio.run(collect("123",7,fetch,datetime(2025,1,1,tzinfo=timezone.utc)))
        self.assertEqual(report["filtered_total"],10)
        self.assertEqual(report["waiting_ratio"],0.6)
        self.assertFalse(report["atomic_snapshot"])
        self.assertNotIn("PRIVATE TEXT",json.dumps(report))
        self.assertEqual(len(calls),2)
        self.assertTrue(all(p["size"]==1 and p["page"]==0 for _,p in calls))

    def test_fail_closed_missing_metadata_and_no_second_request(self):
        calls=[]
        async def fetch(path,params):
            calls.append(params)
            return {"content":[]}
        with self.assertRaises(AuditError):
            asyncio.run(collect("123",7,fetch))
        self.assertEqual(len(calls),1)

    def test_no_live_without_both_flags(self):
        for flags in [(False,False),(True,False),(False,True)]:
            with self.assertRaises(AuditError):
                asyncio.run(run(7,*flags))

    def test_invalid_window(self):
        async def fail(*args):
            self.fail("Network called for invalid window")
        for days in [0,15]:
            with self.assertRaises(AuditError):
                asyncio.run(collect("123",days,fail))

    def test_empty_and_status_mismatch(self):
        async def empty(*args):
            return {"totalElements":0,"content":[]}
        self.assertIsNone(asyncio.run(collect("123",7,empty))["waiting_ratio"])
        async def wrong(*args):
            return {"totalElements":4,"content":[{"status":"REJECTED"}]}
        with self.assertRaises(AuditError):
            asyncio.run(collect("123",7,wrong))
