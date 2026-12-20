import unittest
from agent.seller_report import sample,report


class SellerReportTests(unittest.TestCase):
    def test_synthetic_report(self):
        data=sample()
        data["seller_id"]="PRIVATE_123"
        data["text"]="PRIVATE_TEXT"
        html=report(data)
        self.assertIn("KURGUSAL ÖRNEK",html)
        self.assertIn("%30.0",html)
        self.assertIn("Diğer durumlar kapsam dışıdır",html)
        self.assertNotIn("PRIVATE_123",html)
        self.assertNotIn("PRIVATE_TEXT",html)

    def test_bad_totals(self):
        data=sample()
        data["filtered_total"]=999
        with self.assertRaises(ValueError):
            report(data)

    def test_zero_total(self):
        data=sample()
        data.update(status_counts={"WAITING_FOR_ANSWER":0,"ANSWERED":0},filtered_total=0,waiting_ratio=None)
        self.assertIn("Yeterli gözlem yok",report(data))

    def test_bad_ratio_and_scope(self):
        data=sample()
        data["waiting_ratio"]=0.9
        with self.assertRaises(ValueError):
            report(data)
        data=sample()
        data["atomic_snapshot"]=True
        with self.assertRaises(ValueError):
            report(data)
