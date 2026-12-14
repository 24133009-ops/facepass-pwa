"""Application acceptance preflight and reporting tests; generated local JPEGs only."""
import copy
import importlib.util
import io
import json
from pathlib import Path
import socket
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

spec = importlib.util.spec_from_file_location("application_acceptance",
    Path(__file__).resolve().parents[2] / "scripts" / "verify_aws_recognition.py")
acceptance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acceptance)


class TestApplicationAcceptance(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for filename, color in (("enrollment/one.jpg", "red"), ("enrollment/two.jpg", "blue"),
                                ("query/one.jpg", "green"), ("query/two.jpg", "yellow")):
            target = self.root / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (320, 320), color).save(target, "JPEG", quality=90)
        self.manifest = {"consentConfirmed": True,
            "participants": [{"id": "S001", "enrollment": ["enrollment/one.jpg", "enrollment/two.jpg"]}],
            "runs": [{"id": "r001", "scenario": "normal-front", "photos": ["query/one.jpg"],
                      "expectedPresent": ["S001"], "expectedUnknownCount": 0}]}

    def validate(self, data=None):
        (self.root / "acceptance.json").write_text(json.dumps(self.manifest if data is None else data), encoding="utf-8")
        return acceptance.validate_manifest(self.root)

    def test_complete_validation_is_local_and_query_reuse_across_paired_runs_is_allowed(self):
        self.manifest["runs"].append({**self.manifest["runs"][0], "id": "r002"})
        with patch.object(socket.socket, "connect", side_effect=AssertionError("network")), \
                patch("boto3.Session", side_effect=AssertionError("AWS session")):
            plan = self.validate()
        self.assertEqual(len(plan["runs"]), 2)
        self.assertEqual(plan["participants"][0]["enrollment"][0], (self.root / "enrollment/one.jpg").resolve())

    def test_explicit_boolean_consent_is_required(self):
        for value in (False, None, 1, "true"):
            with self.subTest(value=value):
                self.manifest["consentConfirmed"] = value
                with self.assertRaises(ValueError):
                    self.validate()

    def test_manifest_contract_rejects_identifiers_counts_and_ground_truth(self):
        mutations = [
            lambda data: data["participants"][0].update(id="Actual Name"),
            lambda data: data["participants"][0].update(enrollment=["enrollment/one.jpg"]),
            lambda data: data["runs"][0].update(id="../run"),
            lambda data: data["runs"][0].update(scenario="front view"),
            lambda data: data["runs"][0].update(photos=["query/one.jpg"] * 5),
            lambda data: data["runs"][0].update(expectedPresent=["S002"]),
            lambda data: data["runs"][0].update(expectedPresent=["S001", "S001"]),
            lambda data: data["runs"][0].update(expectedUnknownCount=True),
            lambda data: data["runs"][0].update(expectedUnknownCount=-1),
            lambda data: data.update(realNames=["not allowed"]),
            lambda data: data["participants"].append(copy.deepcopy(data["participants"][0])),
            lambda data: data["runs"].append(copy.deepcopy(data["runs"][0])),
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                data = copy.deepcopy(self.manifest)
                mutation(data)
                with self.assertRaises(ValueError):
                    self.validate(data)

    def test_all_images_are_checked_before_any_aws_session(self):
        self.manifest["runs"].append({"id": "last", "scenario": "normal-front", "photos": ["query/bad.jpg"], "expectedPresent": []})
        (self.root / "query/bad.jpg").write_bytes(b"not a JPEG" * 150)
        with patch("boto3.Session", side_effect=AssertionError("AWS session")):
            with self.assertRaises(ValueError):
                self.validate()

    def test_exact_byte_reuse_is_rejected_even_under_a_different_path(self):
        duplicate = self.root / "query/copied.jpg"
        duplicate.write_bytes((self.root / "enrollment/one.jpg").read_bytes())
        self.manifest["runs"][0]["photos"] = ["query/copied.jpg"]
        with self.assertRaisesRegex(ValueError, "differ"):
            self.validate()
        self.manifest["participants"][0]["enrollment"][1] = "query/copied.jpg"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.validate()

    def test_jpeg_codec_size_and_pixel_limits(self):
        fake = self.root / "query/fake.jpg"
        Image.new("RGB", (320, 320), "black").save(fake, "PNG")
        self.manifest["runs"][0]["photos"] = ["query/fake.jpg"]
        with self.assertRaises(ValueError):
            self.validate()
        fake.write_bytes(b"x" * 999)
        with self.assertRaises(ValueError):
            self.validate()
        fake.write_bytes(b"x" * (5 * 1024 * 1024 + 1))
        with self.assertRaises(ValueError):
            self.validate()
        Image.new("RGB", (5001, 4000), "black").save(fake, "JPEG")
        with self.assertRaises(ValueError):
            self.validate()

    def test_input_escape_and_manifest_escape_are_rejected(self):
        with tempfile.TemporaryDirectory() as outside:
            external = Path(outside) / "photo.jpg"
            Image.new("RGB", (320, 320), "black").save(external, "JPEG")
            self.manifest["runs"][0]["photos"] = [str(external)]
            with self.assertRaises(ValueError):
                self.validate()
            external_manifest = Path(outside) / "acceptance.json"
            external_manifest.write_text(json.dumps(self.manifest), encoding="utf-8")
            with self.assertRaises(ValueError):
                acceptance.validate_manifest(self.root, external_manifest)

    def test_symlink_escape_is_rejected_when_platform_allows_links(self):
        with tempfile.TemporaryDirectory() as outside:
            external = Path(outside) / "photo.jpg"
            Image.new("RGB", (320, 320), "black").save(external, "JPEG")
            try:
                (self.root / "escape.jpg").symlink_to(external)
            except OSError:
                self.skipTest("Creating symbolic links is unavailable")
            self.manifest["runs"][0]["photos"] = ["escape.jpg"]
            with self.assertRaises(ValueError):
                self.validate()

    def test_output_guard_accepts_only_ignored_run_subdirectories(self):
        self.assertEqual(acceptance.guard_output_dir(self.root / "evaluation-results/run", self.root),
                         self.root / "evaluation-results/run")
        self.assertEqual(acceptance.guard_output_dir(self.root / "backend/.aws-sam/run", self.root),
                         self.root / "backend/.aws-sam/run")
        for output in (self.root / "report", self.root / "evaluation-results", self.root / "backend/.aws-sam",
                       self.root / "evaluation-results/../../escaped", self.root / "evaluation-results-other/run"):
            with self.subTest(output=output), self.assertRaises(ValueError):
                acceptance.guard_output_dir(output, self.root)

    def test_prediction_normalization_requires_complete_disjoint_roster(self):
        result = {"present": [{"studentId": "S001", "fullName": "private", "faceId": "private-vector"}],
                  "uncertain": [], "absent": [{"studentId": "S002", "status": "absent"}]}
        self.assertEqual(acceptance.normalize_predictions(result, ["S001", "S002"]), {"S001": "present", "S002": "absent"})
        for malformed in (
                {**result, "absent": []}, {**result, "uncertain": [{"studentId": "S001"}]},
                {**result, "present": [{"studentId": "S003"}]},
                {**result, "present": [{"studentId": "S001", "status": "absent"}]},
                {"present": result["present"], "absent": result["absent"]}):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                acceptance.normalize_predictions(malformed, ["S001", "S002"])

    def test_observations_are_pseudonymous_pre_review_values(self):
        run = self.manifest["runs"][0]
        rows = acceptance.observations_for_run(run, {"S001": "uncertain", "S002": "present"}, 123.4567)
        self.assertEqual(set(rows[0]), set(acceptance.COLUMNS))
        self.assertEqual(rows[0]["predicted_status"], "uncertain")
        self.assertEqual(rows[1]["expected_status"], "absent")
        self.assertEqual(rows[0]["latency_ms"], "123.457")
        self.assertNotIn("photos", json.dumps(rows))
        for latency in (-1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                acceptance.observations_for_run(run, {"S001": "present"}, latency)

    def test_failed_runs_remain_in_attempt_denominator_and_unexecuted_runs_are_separate(self):
        rows = acceptance.observations_for_run(self.manifest["runs"][0], {"S001": "present"}, 500)
        result = acceptance.summarize_attempts([
            {"status": "success"}, {"status": "error", "errorType": "HTTPFailure", "httpStatus": 422},
            {"status": "not_attempted"}], rows)
        self.assertEqual((result["attempt_count"], result["success_count"], result["error_count"]), (2, 1, 1))
        self.assertEqual((result["planned_count"], result["not_attempted_count"]), (3, 1))
        self.assertEqual(result["success_rate"], .5)
        self.assertEqual(result["planned_completion_rate"], .3333)
        self.assertEqual(result["executed_count"], 2)
        self.assertEqual(result["accuracy"]["overall"]["observations"], 1)
        self.assertIsNone(acceptance.summarize_attempts([{"status": "error"}], [])["accuracy"])
        unattempted = acceptance.summarize_attempts([{"status": "not_attempted"}], [])
        self.assertIsNone(unattempted["success_rate"])
        self.assertEqual((unattempted["attempt_count"], unattempted["error_count"]), (0, 0))

    def test_explicit_relative_manifest_is_inside_the_dataset_root(self):
        self.validate()
        plan = acceptance.validate_manifest(self.root, Path("acceptance.json"))
        self.assertEqual(plan["participants"][0]["id"], "S001")

    def test_main_validate_only_never_opens_an_aws_session_or_reports_paths(self):
        self.validate()
        output = self.root / "evaluation-results/validation"
        with patch.object(acceptance, "guard_output_dir", side_effect=lambda value: acceptance_guard(value, self.root)), \
                patch("boto3.Session", side_effect=AssertionError("AWS session")), \
                patch.object(socket.socket, "connect", side_effect=AssertionError("network")), patch("builtins.print"):
            self.assertEqual(acceptance.main(["--data-dir", str(self.root), "--validate-only", "--output-dir", str(output)]), 0)
        report = json.loads((output / "report.json").read_text(encoding="utf-8"))
        self.assertFalse(report["awsCallsMade"])
        self.assertFalse(report["workflowPassed"])
        self.assertNotIn(str(self.root), json.dumps(report))
        self.assertEqual(report["acceptanceDecision"], "needs_group_thresholds_and_real_world_protocol")

    def test_invalid_recipient_is_rejected_before_dataset_reads_or_aws_session(self):
        for recipient in ("test(x)@example.com", "t\u00e9st@example.com", "a" * 255 + "@example.com",
                          "test@example..com", "test\x00@example.com"):
            with self.subTest(recipient=recipient), \
                    patch("boto3.Session", side_effect=AssertionError("AWS session")) as session, \
                    patch.object(acceptance, "validate_manifest", side_effect=AssertionError("dataset read")) as validate, \
                    patch("sys.stderr", new=io.StringIO()), self.assertRaises(SystemExit) as stopped:
                acceptance.main(["--data-dir", str(self.root), "--allow-aws", "--profile", "test-profile",
                    "--region", "ap-southeast-1", "--stack-name", "test-stack", "--confirm", "--recipient", recipient])
            self.assertEqual(stopped.exception.code, 2)
            session.assert_not_called()
            validate.assert_not_called()

    def application(self, *, confirm=False):
        plan = self.validate()
        output = self.root / "evaluation-results/mocked-application"
        output.mkdir(parents=True)
        guard = patch.object(acceptance, "guard_output_dir", side_effect=lambda value: acceptance_guard(value, self.root))
        guard.start()
        self.addCleanup(guard.stop)
        args = SimpleNamespace(region="ap-southeast-1", confirm=confirm, export_csv=False,
                               recipient="own-test@example.test" if confirm else None)
        app = acceptance.ApplicationAcceptance(args, plan, output, "a" * 32)
        app.class_id, app.api, app.token = "qa-class", "https://test.invalid", "private-token"
        app.upload = lambda *args, **kwargs: None
        return app

    def test_failed_scan_records_http_status_and_never_fabricates_absences(self):
        app = self.application()
        upload_id = acceptance.uuid.UUID("67c013f3-70d0-452a-b78c-99296425f1a9")
        session_id = str(acceptance.uuid.uuid5(acceptance.uuid.NAMESPACE_URL,
            f"facepass:{len(app.class_id)}:{app.class_id}:{upload_id}"))
        with patch.object(acceptance.uuid, "uuid4", return_value=upload_id), \
                patch.object(acceptance, "exchange", side_effect=[(202, {"sessionId": session_id}), (422, {})]), \
                patch.object(socket.socket, "connect", side_effect=AssertionError("network")):
            app.scan_run(app.plan["runs"][0], app.report["runs"][0])
        record = app.report["runs"][0]
        self.assertEqual(record["status"], "error")
        self.assertEqual(record["errorType"], "HTTPFailure")
        self.assertEqual([event["httpStatus"] for event in record["httpEvents"]], [202, 422])
        self.assertEqual(app.observations, [])
        self.assertGreaterEqual(record["latency_ms"], 0)
        self.assertNotIn("private-token", json.dumps(app.report))

    def test_uncertain_predictions_are_persisted_and_never_auto_resolved_for_confirmation(self):
        app = self.application(confirm=True)
        upload_id = acceptance.uuid.UUID("67c013f3-70d0-452a-b78c-99296425f1a9")
        session_id = str(acceptance.uuid.uuid5(acceptance.uuid.NAMESPACE_URL,
            f"facepass:{len(app.class_id)}:{app.class_id}:{upload_id}"))
        result = {"sessionId": session_id, "photoCount": 1, "rawPhotoPurged": True,
                  "present": [], "uncertain": [{"studentId": "S001", "fullName": "private name", "boundingBox": {"Left": .1}}],
                  "absent": [], "summary": {"unknownCount": 0}, "reviewFlags": []}
        with patch.object(acceptance.uuid, "uuid4", return_value=upload_id), \
                patch.object(acceptance, "exchange", side_effect=[(202, {"sessionId": session_id}), (200, result)]) as http:
            app.scan_run(app.plan["runs"][0], app.report["runs"][0])
        self.assertEqual(http.call_count, 2)
        self.assertEqual(app.report["runs"][0]["confirmation"], "requires_human_review")
        self.assertTrue(app.report["runs"][0]["requires_human_review"])
        self.assertEqual(app.observations[0]["predicted_status"], "uncertain")
        stored = (app.output_dir / "observations.csv").read_text(encoding="utf-8")
        self.assertIn("uncertain", stored)
        self.assertNotIn("private name", stored)
        self.assertNotIn("boundingBox", stored)

    def test_confirmation_error_preserves_pre_review_predictions_and_scan_latency(self):
        app = self.application(confirm=True)
        upload_id = acceptance.uuid.UUID("67c013f3-70d0-452a-b78c-99296425f1a9")
        session_id = str(acceptance.uuid.uuid5(acceptance.uuid.NAMESPACE_URL,
            f"facepass:{len(app.class_id)}:{app.class_id}:{upload_id}"))
        result = {"sessionId": session_id, "photoCount": 1, "rawPhotoPurged": True,
                  "present": [{"studentId": "S001"}], "uncertain": [], "absent": [],
                  "summary": {"unknownCount": 0}, "reviewFlags": []}
        with patch.object(acceptance.uuid, "uuid4", return_value=upload_id), \
                patch.object(acceptance, "exchange", side_effect=[(202, {"sessionId": session_id}), (200, result), (503, {})]), \
                patch.object(acceptance.time, "monotonic", side_effect=[1, 1.01, 1.02, 1.03]):
            app.scan_run(app.plan["runs"][0], app.report["runs"][0])
        record = app.report["runs"][0]
        self.assertEqual(record["status"], "success")
        self.assertEqual(record["confirmation"], "error")
        self.assertEqual(record["followup_error_type"], "HTTPFailure")
        self.assertEqual(record["latency_ms"], 30)
        self.assertEqual(app.observations[0]["predicted_status"], "present")

    def cleanup_application(self, *, session_status="draft", email_status="none", owner=None):
        app = self.application()
        app.class_may_exist = app.user_may_exist = True
        app.tables = {name: MagicMock() for name in ("ClassesTable", "StudentsTable", "SessionsTable", "AttendanceTable")}
        app.clients = {name: MagicMock() for name in ("s3", "rekognition", "cognito-idp")}
        app.tables["ClassesTable"].scan.return_value = {"Items": [{"classId": app.class_id,
            "teacherId": app.owner if owner is None else owner, "name": app.class_name,
            "collectionId": "facepass-" + app.class_id}]}
        app.tables["SessionsTable"].query.return_value = {"Items": [{"sessionId": "own-session", "status": session_status}]}
        app.tables["StudentsTable"].query.return_value = {"Items": []}
        app.tables["AttendanceTable"].query.return_value = {"Items": [{"studentId": "S001", "emailStatus": email_status}]}
        return app

    def test_cleanup_retains_checkpoints_for_active_scans_and_ambiguous_delivery(self):
        for settings in ({"session_status": "queued"}, {"session_status": "scanning"},
                         {"session_status": "confirming"}, {"email_status": "processing"},
                         {"email_status": "delivery_unknown"}):
            with self.subTest(settings=settings):
                # Each run uses an isolated generated fixture/output directory.
                if (self.root / "evaluation-results/mocked-application").exists():
                    output = self.root / "evaluation-results/mocked-application"
                    for child in output.iterdir():
                        child.unlink()
                    output.rmdir()
                app = self.cleanup_application(**settings)
                self.assertFalse(app.cleanup())
                self.assertEqual(app.journal["phase"], "cleanup_pending")
                for table in app.tables.values():
                    table.delete_item.assert_not_called()
                app.clients["rekognition"].delete_collection.assert_not_called()
                app.clients["cognito-idp"].admin_delete_user.assert_not_called()

    def test_cleanup_requires_both_unique_class_name_and_owner(self):
        app = self.cleanup_application(owner="another-teacher@example.invalid")
        self.assertFalse(app.cleanup())
        app.tables["ClassesTable"].delete_item.assert_not_called()
        app.clients["rekognition"].delete_collection.assert_not_called()

    def test_cleanup_only_deletes_known_photos_and_uses_conditional_class_delete(self):
        app = self.cleanup_application()
        app.keys.add("attendance/own-class/own-upload/0.jpg")
        self.assertTrue(app.cleanup())
        values = app.tables["ClassesTable"].delete_item.call_args.kwargs["ExpressionAttributeValues"]
        self.assertEqual(values, {":owner": app.owner, ":name": app.class_name})
        app.clients["s3"].delete_object.assert_called_once_with(Bucket=app.bucket, Key="attendance/own-class/own-upload/0.jpg")
        app.clients["s3"].list_objects_v2.assert_not_called()


acceptance_guard = acceptance.guard_output_dir


if __name__ == "__main__":
    unittest.main()
