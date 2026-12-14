import importlib.util
import csv
import hashlib
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import Mock, patch
from botocore.exceptions import ClientError
from common.recognition_config import RecognitionConfig

spec = importlib.util.spec_from_file_location("recognition_evaluation", Path(__file__).resolve().parents[2] / "scripts/evaluate_recognition.py")
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


class TestRecognitionEvaluation(unittest.TestCase):
    def dataset(self, directory):
        from PIL import Image
        root = Path(directory)
        enrollment = root / "enrollment" / "subject-A"
        enrollment.mkdir(parents=True)
        for filename, color in (("a.jpg", "red"), ("b.jpg", "green")):
            Image.new("RGB", (500, 400), color).save(enrollment / filename, format="JPEG")
        Image.new("RGB", (600, 400), "blue").save(root / "query.jpg", format="JPEG")
        rows = [{"photo": "query.jpg", "face_id": "f1", "student_id": "subject-A", "enrolled": "true",
                 "lighting": "normal", "distance": "near", "angle": "front", "glasses": "no", "mask": "no",
                 "Left": ".1", "Top": ".1", "Width": ".2", "Height": ".2"}]
        self.write_truth(root, rows)
        return root, rows

    def write_truth(self, root, rows):
        with (root / "ground_truth.csv").open("w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)

    def fake_client(self):
        client = Mock()
        box = {"Left": .1, "Top": .1, "Width": .2, "Height": .2}
        client.detect_faces.return_value = {"FaceDetails": [{"BoundingBox": box}]}
        client.index_faces.return_value = {"FaceRecords": [{"Face": {"FaceId": "private-face-id"}}]}
        client.search_faces_by_image.return_value = {"FaceMatches": [{"Similarity": 95,
            "Face": {"ExternalImageId": hashlib.sha256(b"subject-A").hexdigest()}}]}
        return client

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

    def test_unmatched_rejected_detections_do_not_dilute_false_accept_rate(self):
        box = {"Left": .1, "Top": .1, "Width": .2, "Height": .2}
        truth = [{"student_id": "negative", "enrolled": False, "box": box,
                  **{key: "mock" for key in evaluation.CONDITIONS}}]
        predictions = [{"box": box, "student_id": "wrong", "similarity": 95}]
        predictions += [{"box": {**box, "Left": .7}, "student_id": None, "similarity": 0}] * 9
        result = evaluation.metrics(evaluation.align(truth, predictions), 90)
        self.assertEqual(result["FAR"], 1)
        self.assertEqual(result["negative_samples"], 1)
        self.assertEqual(result["FP"], 1)
        self.assertEqual(result["unannotated_detections"], 9)

    def test_unmatched_accepted_detection_is_fp_without_becoming_annotated_negative(self):
        rows = evaluation.align([], [{"box": {"Left": .1, "Top": .1, "Width": .2, "Height": .2},
                                     "student_id": "wrong", "similarity": 95}])
        result = evaluation.metrics(rows, 90)
        self.assertEqual(result["FP"], 1)
        self.assertEqual(result["negative_samples"], 0)
        self.assertEqual(result["accepted_unannotated_detections"], 1)
        self.assertIsNone(result["FAR"])

    @patch("boto3.Session")
    def test_validate_only_is_offline_and_outputs_only_aggregate_metadata(self, session):
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.dataset(directory)
            output = root / "results" / "validation.json"
            with patch.object(socket.socket, "connect", side_effect=AssertionError("network")):
                self.assertEqual(evaluation.main(["--validate-only", "--data-dir", str(root),
                                                 "--output", str(output)]), 0)
            payload = output.read_text(encoding="utf-8")
            result = json.loads(payload)
            self.assertEqual(result["aws_calls"], 0)
            self.assertEqual(result["dataset_validation"], {"enrolled_identities": 1, "enrollment_images": 2,
                "query_images": 1, "unique_query_images": 1, "ground_truth_faces": 1})
            self.assertNotIn("subject-A", payload)
            self.assertNotIn(str(root), payload)
            session.assert_not_called()

    @patch("boto3.Session")
    def test_invalid_query_is_rejected_before_any_aws_session(self, session):
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.dataset(directory)
            (root / "query.jpg").write_bytes(b"not a JPEG")
            journal = root / "private" / "journal.json"
            with self.assertRaises(ValueError):
                evaluation.live(root, "unused", "unused", journal)
            self.assertFalse(journal.exists())
            session.assert_not_called()

    @patch("boto3.Session")
    def test_renamed_duplicate_enrollment_and_split_leakage_rejected_offline(self, session):
        for duplicate_enrollment in (True, False):
            with self.subTest(duplicate_enrollment=duplicate_enrollment), tempfile.TemporaryDirectory() as directory:
                root, _ = self.dataset(directory)
                first = root / "enrollment" / "subject-A" / "a.jpg"
                target = first.with_name("b.jpg") if duplicate_enrollment else root / "query.jpg"
                target.write_bytes(first.read_bytes())
                with self.assertRaises(ValueError):
                    evaluation.live(root, "unused", "unused")
        session.assert_not_called()

    @patch("boto3.Session")
    def test_wrong_sample_count_and_bad_box_fail_before_cloud_access(self, session):
        for wrong_count in (True, False):
            with self.subTest(wrong_count=wrong_count), tempfile.TemporaryDirectory() as directory:
                root, rows = self.dataset(directory)
                if wrong_count:
                    (root / "enrollment" / "subject-A" / "b.jpg").unlink()
                else:
                    rows[0]["Width"] = ".95"
                    self.write_truth(root, rows)
                with self.assertRaises(ValueError):
                    evaluation.live(root, "unused", "unused")
        session.assert_not_called()

    def test_query_content_can_be_reused_between_paired_observations(self):
        with tempfile.TemporaryDirectory() as directory:
            root, rows = self.dataset(directory)
            (root / "query-paired.jpg").write_bytes((root / "query.jpg").read_bytes())
            rows.append({**rows[0], "photo": "query-paired.jpg"})
            self.write_truth(root, rows)
            summary = evaluation.validate_dataset(root)["summary"]
            self.assertEqual(summary["query_images"], 2)
            self.assertEqual(summary["unique_query_images"], 1)

    @patch("boto3.Session")
    def test_success_journal_is_private_of_participant_paths_and_face_ids(self, session):
        client = self.fake_client()
        session.return_value.client.return_value = client
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.dataset(directory)
            path = root / "private" / "journal.json"
            rows, operations = evaluation.live(root, "unused", "unused", path)
            self.assertEqual(len(rows), 1)
            self.assertEqual(operations, {"DetectFaces": 3, "IndexFaces": 2, "SearchFacesByImage": 1})
            journal = json.loads(path.read_text())
            self.assertEqual(journal["status"], "completed")
            self.assertEqual(journal["cleanup"], "deleted")
            self.assertRegex(journal["collection_id"], r"^facepass-eval-[0-9a-f]{32}$")
            self.assertEqual(set(journal), {"collection_id", "status", "cleanup"})
            self.assertNotIn("subject-A", path.read_text())
            self.assertNotIn("private-face-id", path.read_text())
            self.assertEqual(client.search_faces_by_image.call_args.kwargs["MaxFaces"], 100)

    @patch("boto3.Session")
    def test_ambiguous_create_is_cleaned_up_and_original_timeout_is_preserved(self, session):
        client = self.fake_client()
        original = TimeoutError("private AWS information")
        client.create_collection.side_effect = original
        session.return_value.client.return_value = client
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.dataset(directory)
            path = root / "journal.json"
            with self.assertRaises(TimeoutError) as caught:
                evaluation.live(root, "unused", "unused", path)
            self.assertIs(caught.exception, original)
            client.delete_collection.assert_called_once_with(CollectionId=client.create_collection.call_args.kwargs["CollectionId"])
            self.assertEqual(json.loads(path.read_text())["cleanup"], "deleted")
            self.assertNotIn("private AWS information", path.read_text())

    @patch("boto3.Session")
    def test_preexisting_collection_is_preserved(self, session):
        client = self.fake_client()
        original = ClientError({"Error": {"Code": "ResourceAlreadyExistsException"}}, "CreateCollection")
        client.create_collection.side_effect = original
        session.return_value.client.return_value = client
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.dataset(directory)
            path = root / "journal.json"
            with self.assertRaises(ClientError) as caught:
                evaluation.live(root, "unused", "unused", path)
            self.assertIs(caught.exception, original)
            self.assertEqual(json.loads(path.read_text())["cleanup"], "preserved_preexisting")
            client.delete_collection.assert_not_called()

    @patch("boto3.Session")
    def test_cleanup_failure_does_not_mask_original_error(self, session):
        client = self.fake_client()
        original = ValueError("private participant information")
        client.index_faces.side_effect = original
        client.delete_collection.side_effect = RuntimeError("cleanup unavailable")
        session.return_value.client.return_value = client
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.dataset(directory)
            path = root / "journal.json"
            with self.assertRaises(ValueError) as caught:
                evaluation.live(root, "unused", "unused", path)
            self.assertIs(caught.exception, original)
            self.assertEqual(json.loads(path.read_text())["cleanup"], "failed")
            self.assertNotIn("private participant information", path.read_text())

    @patch("boto3.Session")
    def test_cleanup_failure_after_success_is_not_reported_as_success(self, session):
        client = self.fake_client()
        client.delete_collection.side_effect = RuntimeError("cleanup unavailable")
        session.return_value.client.return_value = client
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.dataset(directory)
            path = root / "journal.json"
            with self.assertRaises(RuntimeError):
                evaluation.live(root, "unused", "unused", path)
            journal = json.loads(path.read_text())
            self.assertEqual((journal["status"], journal["cleanup"]), ("cleanup_failed", "failed"))

    @patch("boto3.Session")
    def test_existing_journal_is_never_overwritten(self, session):
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.dataset(directory)
            path = root / "journal.json"
            old = '{"collection_id":"old-owned-collection","status":"failed","cleanup":"failed"}'
            path.write_text(old)
            with self.assertRaises(FileExistsError):
                evaluation.live(root, "unused", "unused", path)
            self.assertEqual(path.read_text(), old)
            session.assert_not_called()

    @patch("boto3.Session")
    def test_cli_uses_unique_sibling_journal_for_live_run(self, session):
        session.return_value.client.return_value = self.fake_client()
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.dataset(directory)
            output = root / "results" / "report.json"
            self.assertEqual(evaluation.main(["--allow-aws", "--data-dir", str(root), "--output", str(output)]), 0)
            journals = list(output.parent.glob("report.*.journal.json"))
            self.assertEqual(len(journals), 1)
            self.assertEqual(json.loads(journals[0].read_text())["cleanup"], "deleted")
            result = json.loads(output.read_text())
            self.assertEqual((result["mode"], result["status"]), ("aws", "completed"))
            self.assertNotIn("subject-A", output.read_text())
            self.assertNotIn("private-face-id", output.read_text())

    @patch("boto3.Session")
    def test_failed_validation_replaces_stale_success_report_without_private_details(self, session):
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.dataset(directory)
            output = root / "report.json"
            output.write_text('{"status":"completed","old_score":100}')
            (root / "query.jpg").write_bytes(b"invalid")
            with self.assertRaises(SystemExit) as caught:
                evaluation.main(["--validate-only", "--data-dir", str(root), "--output", str(output)])
            self.assertEqual(caught.exception.code, 1)
            result = json.loads(output.read_text())
            self.assertEqual(result["status"], "incomplete")
            self.assertNotIn("old_score", result)
            self.assertNotIn("subject-A", output.read_text())
            session.assert_not_called()

    @patch("boto3.Session")
    def test_not_found_cleanup_after_ambiguous_create_is_safe(self, session):
        client = self.fake_client()
        original = TimeoutError("create timeout")
        client.create_collection.side_effect = original
        client.delete_collection.side_effect = ClientError({"Error": {"Code": "ResourceNotFoundException"}}, "DeleteCollection")
        session.return_value.client.return_value = client
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.dataset(directory)
            path = root / "journal.json"
            with self.assertRaises(TimeoutError) as caught:
                evaluation.live(root, "unused", "unused", path)
            self.assertIs(caught.exception, original)
            self.assertEqual(json.loads(path.read_text())["cleanup"], "not_found")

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
