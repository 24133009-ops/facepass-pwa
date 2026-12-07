"""Exercise the S3 notification -> recognition -> result API contract without AWS credentials."""
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
os.environ.setdefault("AWS_DEFAULT_REGION", "ap-southeast-1")

from botocore.exceptions import ClientError
from handlers import attendance_handler as api
from handlers import attendance_photo_handler as worker


class PhotoEventTests(unittest.TestCase):
    def setUp(self):
        self.db = self.enterContext(patch.object(worker, "db"))
        self.s3 = self.enterContext(patch.object(worker, "s3"))
        self.rek = self.enterContext(patch.object(worker, "rek"))
        self.enterContext(patch.object(worker, "PHOTO_BUCKET", "photos"))
        self.ctx = Mock(aws_request_id="run")
        self.ctx.get_remaining_time_in_millis.return_value = 90000
        self.key = "attendance/teacher/class+one/session.jpg"
        self.record = {
            "eventSource": "aws:s3", "eventName": "ObjectCreated:Post",
            "s3": {"bucket": {"name": "photos"},
                   "object": {"key": self.key.replace("+", "%2B"), "eTag": "abcd"}},
        }
        self.db.claim_scan.return_value = {"teacherId": "teacher", "scanAttempts": 1}
        self.db.get_class.return_value = {"teacherId": "teacher", "collectionId": "faces", "name": "Class"}
        self.s3.get_object.return_value = {"Body": io.BytesIO(b"classroom")}
        self.rek.detect_and_crop_all_faces.return_value = []
        self.db.get_students_by_class.return_value = [{"studentId": "S1"}]

    def deliver(self):
        worker.lambda_handler({"Records": [self.record]}, self.ctx)

    def result(self, session):
        event = {"rawPath": "/api/classes/class+one/attendance/session/result",
                 "requestContext": {"http": {"method": "GET"}},
                 "pathParameters": {"classId": "class+one", "sessionId": "session"}}
        with patch.object(api, "verify_class_ownership", return_value=(True, {})), \
                patch.object(api.db, "get_session", return_value=session), patch.object(api, "s3", self.s3):
            return api.lambda_handler(event, None)

    def test_upload_to_review_and_duplicate_delivery(self):
        self.deliver()
        self.db.claim_scan.assert_called_once_with("class+one", "session", self.key, "run", 91)
        self.s3.get_object.assert_called_once_with(Bucket="photos", Key=self.key, IfMatch='"abcd"')
        self.rek.detect_and_crop_all_faces.assert_called_once_with(b"classroom", padding_ratio=0.20)
        saved = self.s3.put_object.call_args.kwargs
        self.assertTrue(saved["Key"].startswith("scan-results/"))
        self.db.finish_scan.assert_called_once_with("class+one", "session", "run", "draft", saved["Key"])
        self.s3.get_object.return_value = {"Body": io.BytesIO(saved["Body"])}
        response = self.result({"status": "draft", "resultKey": saved["Key"]})
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(json.loads(response["body"])["absent"][0]["studentId"], "S1")
        self.db.claim_scan.return_value = None
        self.deliver()
        self.assertEqual(self.rek.detect_and_crop_all_faces.call_count, 1)

    def test_non_attendance_upload_is_ignored(self):
        self.record["s3"]["object"]["key"] = "enrollments/teacher/class/student.jpg"
        self.deliver()
        self.db.claim_scan.assert_not_called()

    def test_wrong_class_owner_cannot_run_recognition(self):
        self.db.get_class.return_value["teacherId"] = "another teacher"
        self.deliver()
        self.db.finish_scan.assert_called_once_with("class+one", "session", "run", "failed")
        self.s3.get_object.assert_not_called()

    def test_transient_failure_retries_and_terminal_failure_is_visible(self):
        self.s3.get_object.side_effect = ClientError({"Error": {"Code": "SlowDown"}}, "GetObject")
        with self.assertRaises(ClientError):
            self.deliver()
        self.db.finish_scan.assert_called_with("class+one", "session", "run", "pending")
        self.db.claim_scan.return_value["scanAttempts"] = 3
        self.deliver()
        self.db.finish_scan.assert_called_with("class+one", "session", "run", "failed")
        for state, status in [("pending", 202), ("processing", 202), ("failed", 422)]:
            self.assertEqual(self.result({"status": state})["statusCode"], status)
        self.assertEqual(self.result(None)["statusCode"], 404)
        self.assertEqual(self.result({"status": "draft"})["statusCode"], 404)
