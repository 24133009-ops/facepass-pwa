"""Verify metrics, including abstentions; these are not recognition benchmarks."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("evaluate", Path(__file__).resolve().parents[1] / "tools/evaluate_attendance.py")
metrics = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metrics)


class TestEvaluation(unittest.TestCase):
    def rows(self):
        return [dict(run_id="r1", student_id=str(index), scenario="synthetic", photo_count="2",
            expected_status=truth, predicted_status=prediction, latency_ms="100")
            for index, (truth, prediction) in enumerate([
                ("present", "present"), ("present", "uncertain"),
                ("present", "absent"), ("absent", "present"), ("absent", "absent")])]

    def test_abstentions_do_not_inflate_recall_or_hide_coverage(self):
        result = metrics.evaluate(self.rows())["overall"]
        self.assertEqual(result["present_recall"], 0.3333)
        self.assertEqual(result["present_precision"], 0.5)
        self.assertEqual(result["false_present_rate"], 0.5)
        self.assertEqual(result["false_absent_rate"], 0.3333)
        self.assertEqual(result["manual_review_rate"], 0.2)
        self.assertEqual(result["runs"], 1)

    def test_duplicate_observations_rejected(self):
        rows = self.rows()
        with self.assertRaises(ValueError):
            metrics.evaluate(rows + [rows[0]])

    def test_invalid_or_mixed_latency_rejected(self):
        for latency in ("nan", "-1", "200"):
            rows = self.rows()
            rows[0]["latency_ms"] = latency
            with self.assertRaises(ValueError):
                metrics.evaluate(rows)

    def test_zero_denominator_is_unknown_not_zero(self):
        result = metrics.evaluate(self.rows()[:1])["overall"]
        self.assertIsNone(result["false_present_rate"])


if __name__ == "__main__":
    unittest.main()
