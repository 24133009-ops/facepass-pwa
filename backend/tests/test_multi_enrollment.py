import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend/src"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
os.environ.setdefault("AWS_DEFAULT_REGION", "ap-southeast-1")

from botocore.exceptions import ClientError
from common import dynamodb, rekognition
from handlers import enrollment_handler as handler
from common import attendance
from evaluate_thresholds import evaluate, read_probes


class EnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.keys = [f"enrollments/teacher/cls/S1/operation/{i}.jpg" for i in range(3)]
        self.enterContext(patch.object(handler, "read_jpeg", side_effect=lambda response: response["Body"].read()))
        for name in ("s3", "rek", "db", "verify_class_ownership", "get_teacher_id"):
            mocked = self.enterContext(patch.object(handler, name))
            setattr(self, name, mocked)
        self.get_teacher_id.return_value = "teacher"
        self.verify_class_ownership.return_value = (True, {"collectionId": "class-collection"})
        self.db.get_student.return_value = {"faceIds": ["old"]}
        self.s3.get_object.side_effect = lambda **kw: {"Body": io.BytesIO(kw["Key"].encode())}
        self.rek.index_student_face.side_effect = lambda c, s, data: ([data.decode().split("/")[-1]], "")
        self.db.begin_enrollment.return_value = True

    def request(self, body=None):
        event = {"requestContext": {"http": {"method": "POST" if body is not None else "GET"}},
                 "pathParameters": {"classId": "cls", "studentId": "S1"}}
        if body is not None:
            event["body"] = json.dumps({"consentAgreed": True, "consentAt": "2026-12-02T08:00:00Z", "consentVersion": "2026-12-03", "operationId": "operation", **body})
        else:
            self.s3.generate_presigned_post.return_value = {"fields": {}, "url": "test"}
        result = handler.lambda_handler(event, None)
        return result["statusCode"], json.loads(result["body"])

    def test_unique_signed_uploads(self):
        keys = [self.request()[1]["s3Key"] for _ in range(3)]
        self.assertEqual(len(set(keys)), 3)
        self.assertEqual([c.kwargs["Key"] for c in self.s3.generate_presigned_post.call_args_list], keys)
        for key in keys:
            self.assertRegex(key, r"^enrollments/teacher/cls/S1/[0-9a-f-]{36}/0\.jpg$")

    def test_processes_every_angle(self):
        status, data = self.request({"s3Keys": self.keys})
        self.assertEqual((status, data["registeredCount"]), (200, 3))
        self.assertTrue(data["rawPhotoPurged"])
        self.assertEqual([c.args[2] for c in self.rek.index_student_face.call_args_list],
                         [key.encode() for key in self.keys])
        self.assertEqual({c.kwargs["Key"] for c in self.s3.delete_object.call_args_list}, set(self.keys))
        self.assertEqual(self.db.checkpoint_enrollment.call_count, 3)

    def test_partial_result_keeps_other_angles(self):
        self.rek.index_student_face.side_effect = [(["one"], ""), ([], "two faces"), (["three"], "")]
        status, data = self.request({"s3Keys": self.keys})
        self.assertEqual(status, 400)
        self.db.finish_enrollment.assert_not_called()
        self.rek.delete_student_faces_from_collection.assert_called_once_with("class-collection", ["one"])
        self.assertEqual(self.rek.index_student_face.call_count, 2)

    def test_invalid_batches_never_touch_photos(self):
        for keys in ([], self.keys + ["extra"], [self.keys[0]] * 2, "wrong", [{}]):
            with self.subTest(keys=keys):
                self.assertEqual(self.request({"s3Keys": keys})[0], 400)
        self.assertEqual(self.request({"s3Keys": self.keys, "s3Key": self.keys[0]})[0], 400)
        self.assertEqual(self.request({"s3Keys": [self.keys[0], self.keys[1].replace("/S1/", "/S2/")]})[0], 403)
        self.assertEqual(self.request({"s3Keys": self.keys, "consentAgreed": "true"})[0], 403)
        self.assertEqual(self.request({"s3Keys": self.keys, "consentAt": "yesterday"})[0], 400)
        self.s3.get_object.assert_not_called()
        self.s3.delete_object.assert_not_called()

    def test_purge_failure_is_reported(self):
        self.s3.delete_object.side_effect = [RuntimeError(), None]
        status, data = self.request({"s3Keys": self.keys[:2]})
        self.assertEqual((status, data["registeredCount"], data["rawPhotoPurged"]), (200, 2, False))

    def test_write_error_does_not_report_registration(self):
        self.db.finish_enrollment.side_effect = RuntimeError()
        status, data = self.request({"s3Key": self.keys[0]})
        self.assertEqual(status, 503)
        self.assertNotIn("faceIds", data)
        self.rek.delete_student_faces_from_collection.assert_not_called()

    def test_missing_object_does_not_skip_following_photo(self):
        self.s3.get_object.side_effect = [ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject"),
                                          {"Body": io.BytesIO(b"remaining")}]
        status, data = self.request({"s3Keys": self.keys[:2]})
        self.assertEqual(status, 503)
        self.assertEqual(self.s3.get_object.call_count, 1)
        self.db.finish_enrollment.assert_not_called()

    def test_duplicate_append_recovers_from_concurrent_write(self):
        with patch.object(dynamodb, "students_tbl") as table:
            table.update_item.side_effect = ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")
            self.assertFalse(dynamodb.begin_enrollment("c", "s", "operation", {}))
            table.update_item.side_effect = None
            table.update_item.return_value = {"Attributes": {"faceIds": ["concurrent-face"]}}
            snapshot = dynamodb.begin_enrollment("c", "s", "operation", {})
            self.assertEqual(snapshot["faceIds"], ["concurrent-face"])


class RecognitionTests(unittest.TestCase):
    def test_group_scan_uses_registered_faces_and_raw_boundary_scores(self):
        roster = [{"studentId": sid, "faceIds": [sid]} for sid in ("a", "b", "c", "d")]
        candidates = [("a", "a", 89.96), ("b", "b", 92), ("b", "b", 98),
                      ("c", "unlinked", 99), ("d", "d", 80)]
        db = self.enterContext(patch.object(attendance, "db"))
        rek = self.enterContext(patch.object(attendance, "rek"))
        db.get_students_by_class.return_value = roster
        db.claim_scan.return_value = True
        self.enterContext(patch.object(attendance, "read_jpeg", return_value=b"group"))
        rek.detect_and_crop_all_faces.return_value = [
            {"croppedBytes": b"crop", "boundingBox": {}, "confidence": 99} for _ in candidates]
        rek.search_face_in_collection.side_effect = [
            {"studentId": sid, "faceId": fid, "similarity": score} for sid, fid, score in candidates]
        data = attendance.scan({"sessionId": "upload", "s3Keys": ["attendance/teacher/cls/upload/0.jpg"]},
            "cls", {"collectionId": "faces", "name": "Lớp"}, "attendance/teacher/cls/", unittest.mock.Mock(), "photos", None)
        self.assertEqual(data["present"], [])
        self.assertEqual(next(x for x in data["uncertain"] if x["studentId"] == "b")["similarity"], 98)
        self.assertEqual([x["studentId"] for x in data["uncertain"]], ["a", "b", "d"])
        self.assertEqual([x["studentId"] for x in data["absent"]], ["c"])
        self.assertEqual(len(data["unknowns"]), 1)

    def test_enrollment_rejects_group_and_empty_index(self):
        with patch.object(rekognition, "rekognition") as client:
            client.detect_faces.return_value = {"FaceDetails": [{}, {}]}
            self.assertTrue(rekognition.index_student_face("c", "s", b"photo")[1])
            client.index_faces.assert_not_called()
            client.detect_faces.return_value = {"FaceDetails": [{}]}
            client.index_faces.return_value = {"FaceRecords": []}
            self.assertTrue(rekognition.index_student_face("c", "s", b"photo")[1])

    def test_search_preserves_threshold_precision(self):
        with patch.object(rekognition, "rekognition") as client:
            client.search_faces_by_image.return_value = {"FaceMatches": [
                {"Face": {"FaceId": "f", "ExternalImageId": "s"}, "Similarity": 89.96}]}
            self.assertEqual(rekognition.search_face_in_collection("c", b"crop")["similarity"], 89.96)

    def test_threshold_counts_and_nonmatches(self):
        rows = read_probes(io.StringIO("enrolled,correct_candidate,similarity\n1,1,90\n1,1,89.96\n1,1,80\n1,1,79.9\n0,0,97\n1,0,\n"))
        self.assertEqual(evaluate(rows, 80, 90), [6, 5, 1, 1, 2, 2])
        with self.assertRaises(ValueError):
            read_probes(io.StringIO("enrolled,correct_candidate,similarity\n0,1,97"))
        with self.assertRaises(ValueError):
            evaluate(rows, 90, 80)
