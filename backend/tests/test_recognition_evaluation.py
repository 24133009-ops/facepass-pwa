import importlib.util
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch
from common.recognition_config import RecognitionConfig

spec = importlib.util.spec_from_file_location("recognition_evaluation", Path(__file__).resolve().parents[2] / "scripts/evaluate_recognition.py")
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


class TestRecognitionEvaluation(unittest.TestCase):
    def test_metrics_penalize_wrong_identity_and_include_negative_people(self):
        result = evaluation.metrics([
            {"enrolled": True, "expected": "a", "predicted": "a", "similarity": 90},
            {"enrolled": True, "expected": "b", "predicted": "a", "similarity": 95},
            {"enrolled": True, "expected": "c", "predicted": None, "similarity": 0},
            {"enrolled": False, "expected": "n", "predicted": "a", "similarity": 92}], 90)
        self.assertEqual((result["TP"], result["FP"], result["FN"]), (1, 2, 2))
        self.assertEqual(result["FAR"], 1)
        self.assertEqual(result["FRR"], .333333)

    def test_zero_denominator_is_none(self):
        self.assertIsNone(evaluation.metrics([], 90)["FAR"])

    def test_threshold_sweep_contains_no_identity_or_path(self):
        text = json.dumps(evaluation.report([{"enrolled": True, "expected": "private-person",
            "predicted": "private-person", "similarity": 91}], "mock", 0, {}))
        self.assertNotIn("private-person", text)
        self.assertEqual(len(json.loads(text)["threshold_sweep"]), 30)

    def test_missing_detection_counts_as_false_negative(self):
        truth = [{"student_id": "a", "enrolled": True, **{key: "mock" for key in evaluation.CONDITIONS},
                  "box": {"Left": .1, "Top": .1, "Width": .2, "Height": .2}}]
        self.assertEqual(evaluation.metrics(evaluation.align(truth, []), 80)["FN"], 1)

    def test_mock_makes_no_network_calls(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(socket.socket, "connect", side_effect=AssertionError("network")):
            output = Path(directory) / "result.json"
            self.assertEqual(evaluation.main(["--mock", "--output", str(output)]), 0)
            self.assertEqual(json.loads(output.read_text())["mode"], "mock")

    def test_environment_override_and_invalid_thresholds(self):
        with patch.dict("os.environ", {"FACE_SEARCH": "75", "FACE_PRESENT": "92"}):
            self.assertEqual(RecognitionConfig.from_environment().search, 75)
        for value in ("nan", "101", "-1"):
            with patch.dict("os.environ", {"FACE_SEARCH": value}), self.assertRaises(ValueError):
                RecognitionConfig.from_environment()
        with patch.dict("os.environ", {"FACE_SEARCH": "95", "FACE_PRESENT": "90"}), self.assertRaises(ValueError):
            RecognitionConfig.from_environment()
