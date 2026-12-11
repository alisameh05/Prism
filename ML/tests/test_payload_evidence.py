import unittest

from prism_ml.payload_evidence import breakdown, has_payload_evidence

BACKGROUND = "GET /v3/signin/identifier HTTP/1.1\nHost: accounts.example.test\nAccept: text/html,*/*;q=0.8\nReferer: https://accounts.example.test/\n\n"
ATTACK = "GET /p?id=1'%20or%201=1-- HTTP/1.1\nHost: a.test\n\n"


class EvidenceTests(unittest.TestCase):
    def test_background_traffic_has_no_evidence_and_a_payload_does(self) -> None:
        self.assertFalse(has_payload_evidence(BACKGROUND))
        self.assertTrue(has_payload_evidence(ATTACK))

    def test_breakdown_splits_recall_by_evidence(self) -> None:
        ledger = [
            {"model_id": "ann", "member_key": "a", "reference_class": "sql_injection", "predicted_class": "sql_injection"},
            {"model_id": "ann", "member_key": "b", "reference_class": "sql_injection", "predicted_class": "normal"},
            {"model_id": "ann", "member_key": "c", "reference_class": "sql_injection", "predicted_class": "sql_injection"},
        ]
        report = breakdown(ledger, {"a": True, "b": False, "c": False}, ["normal", "sql_injection"])
        entry = report["ann"]["sql_injection"]
        self.assertEqual(entry["with_evidence"], {"rows": 1, "recall": 1.0})
        self.assertEqual(entry["without_evidence"], {"rows": 2, "recall": 0.5})
        self.assertAlmostEqual(entry["share_without_evidence"], 2 / 3)
        self.assertEqual(report["ann"]["normal"]["with_evidence"], {"rows": 0, "recall": None})


if __name__ == "__main__":
    unittest.main()
