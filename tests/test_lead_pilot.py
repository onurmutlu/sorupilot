import unittest
from agent.pilot import demo,page,server
import http.client
import threading


class PilotTests(unittest.TestCase):
    def test_synthetic_flow(self):
        result=demo()
        self.assertTrue(result["synthetic_only"])
        self.assertEqual(result["external_calls"],0)
        self.assertEqual(len(result["pipeline"]["prepared"]),3)
        self.assertEqual(result["suppression_count"],1)
        self.assertEqual(len(result["staged"]),3)
        self.assertTrue(all(x["name"].startswith("Kurgusal") for x in result["staged"]))
        self.assertNotIn("do_not_contact",[x["status"] for x in result["staged"]])
        self.assertIn("TEST ORTAMI",page(result))

    def test_query_parameters_do_not_change_routing(self):
        srv=server(0)
        thread=threading.Thread(target=srv.serve_forever,daemon=True)
        thread.start()
        try:
            for route,status in (("/?utm_source=chatgpt.com",200),
                                 ("/health?test=1",200),("/v1/demo?test=1",200),("/report?utm_source=chatgpt.com",200),
                                 ("/missing?test=1",404)):
                conn=http.client.HTTPConnection("127.0.0.1",srv.server_port,timeout=3)
                conn.request("GET",route)
                res=conn.getresponse()
                self.assertEqual(res.status,status)
                res.read()
                conn.close()
        finally:
            srv.shutdown()
            srv.server_close()
            thread.join()

    def test_scenarios(self):
        queue=demo("queue")
        self.assertEqual(queue["status_counts"]["drafted"],3)
        approved=demo("approve")
        self.assertEqual(approved["status_counts"]["approved"],1)
        rejected=demo("reject")
        self.assertEqual(rejected["suppression_count"],1)
        self.assertNotIn("Kurgusal Ev & Yaşam",[item["name"] for item in rejected["drafts"]])
        opted=demo("optout")
        self.assertEqual(opted["suppression_count"],1)
        self.assertNotIn("Kurgusal Teknoloji",[item["name"] for item in opted["drafts"]])
        self.assertEqual(demo("queue")["status_counts"]["drafted"],3)
        self.assertIn('scenario=approve',page(queue))
        with self.assertRaises(ValueError):
            demo("unknown")
