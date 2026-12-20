import unittest
from agent.pilot import demo,page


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
