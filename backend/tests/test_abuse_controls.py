import copy
import io
import unittest
from unittest.mock import MagicMock, patch
from common import rekognition as rek, attendance, dynamodb as db
from common.images import read_jpeg
from common.operations import RequestError
from jpeg_fixture import JPEG, FACE


class TestUploadValidation(unittest.TestCase):
    def test_valid_jpeg_is_bounded_and_closed(self):
        stream = io.BytesIO(JPEG)
        self.assertEqual(read_jpeg({"ContentType": "image/jpeg", "Body": stream}), JPEG)
        self.assertTrue(stream.closed)

    def test_wrong_type_magic_and_size_rejected(self):
        for kind, data in (("text/html", JPEG), ("image/jpeg", b"not jpeg" * 200),
                           ("image/jpeg", JPEG[:20]), ("image/jpeg", b"\xff\xd8\xff" + b"x" * 5242880)):
            with self.subTest(kind=kind, size=len(data)), self.assertRaises(RequestError):
                read_jpeg({"ContentType": kind, "Body": io.BytesIO(data)})


class TestEnrollmentAbuse(unittest.TestCase):
    @patch("common.rekognition.rekognition")
    def test_foreign_face_rejected_before_index(self, client):
        client.detect_faces.return_value = {"FaceDetails": [FACE]}
        client.search_faces_by_image.return_value = {"FaceMatches": [
            {"Similarity": 98, "Face": {"ExternalImageId": "other"}}]}
        with self.assertRaises(RequestError) as caught:
            rek.index_student_face("collection", "student", JPEG)
        self.assertEqual(caught.exception.status, 409)
        client.index_faces.assert_not_called()

    @patch("common.rekognition.rekognition")
    def test_own_face_samples_are_allowed(self, client):
        client.detect_faces.return_value = {"FaceDetails": [FACE]}
        client.search_faces_by_image.return_value = {"FaceMatches": [
            {"Similarity": 98, "Face": {"ExternalImageId": "student"}}]}
        client.index_faces.return_value = {"FaceRecords": [{"Face": {"FaceId": "new"}}]}
        self.assertEqual(rek.index_student_face("collection", "student", JPEG)[0], ["new"])

    @patch("common.rekognition.rekognition")
    def test_quality_pose_size_confidence_and_occlusion_rejected(self, client):
        cases = [{"Confidence": 50}, {"Pose": {"Yaw": 70, "Pitch": 0, "Roll": 0}},
            {"BoundingBox": {"Width": .01, "Height": .01}},
            {"FaceOccluded": {"Value": True, "Confidence": 99}},
            {"Quality": {"Brightness": 5, "Sharpness": 90}},
            {"Quality": {"Brightness": 90, "Sharpness": 5}}]
        for overrides in cases:
            with self.subTest(overrides=overrides):
                face = {**copy.deepcopy(FACE), **overrides}
                client.detect_faces.return_value = {"FaceDetails": [face]}
                self.assertTrue(rek.index_student_face("collection", "student", JPEG)[1])
        client.index_faces.assert_not_called()

    @patch("common.rekognition.rekognition")
    def test_multiple_samples_of_one_identity_do_not_mask_runner_up(self, client):
        client.search_faces_by_image.return_value = {"FaceMatches": [
            {"Similarity": 96, "Face": {"ExternalImageId": "a", "FaceId": "a1"}},
            {"Similarity": 95, "Face": {"ExternalImageId": "a", "FaceId": "a2"}},
            {"Similarity": 94, "Face": {"ExternalImageId": "b", "FaceId": "b1"}}]}
        result = rek.search_face_in_collection("collection", b"face")
        self.assertTrue(result["ambiguous"])
        self.assertEqual([candidate["studentId"] for candidate in result["candidates"]], ["a", "b"])


class TestAttendanceFlags(unittest.TestCase):
    @patch("common.dynamodb.fail_scan")
    @patch("common.dynamodb.finish_scan")
    @patch("common.dynamodb.claim_scan", return_value=True)
    @patch("common.dynamodb.get_students_by_class", return_value=[{"studentId": "a", "faceIds": ["f"]}])
    @patch("common.rekognition.search_face_in_collection", return_value={"studentId": "a", "faceId": "f", "similarity": 98})
    @patch("common.rekognition.detect_and_crop_all_faces")
    def test_duplicate_in_one_photo_flags_and_forces_review(self, detect, search, roster, claim, finish, fail):
        face = {"croppedBytes": b"face", "boundingBox": FACE["BoundingBox"], "confidence": 99}
        detect.return_value = [face, face]
        s3 = MagicMock()
        s3.get_object.return_value = {"ContentType": "image/jpeg", "Body": io.BytesIO(JPEG)}
        result = attendance.scan({"sessionId": "upload", "s3Keys": ["attendance/t/c/upload/0.jpg"]},
                                 "c", {}, "attendance/t/c/", s3, "bucket", None)
        self.assertEqual(result["present"], [])
        self.assertEqual(len(result["uncertain"]), 1)
        self.assertEqual(result["reviewFlags"][0]["reasons"], ["duplicate_identity_in_photo"])

    @patch("common.dynamodb.get_students_by_class", return_value=[{"studentId": "a"}])
    @patch("common.dynamodb.get_session")
    @patch("common.dynamodb.claim_confirmation")
    def test_missing_visual_review_is_blocked_before_confirmation(self, claim, session, roster):
        session.return_value = {"status": "draft", "scanResult": {"reviewFlags": [{"id": "0:1"}]}}
        with self.assertRaises(RequestError):
            attendance.confirm({"records": [{"studentId": "a", "status": "present"}]}, "c", "s", {}, "t", None)
        claim.assert_not_called()

    @patch("common.dynamodb.sessions_tbl")
    def test_audit_is_conditioned_and_not_overwritten_on_resume(self, table):
        db.record_confirmation_audit("c", "s", "digest", "actor", ["0:1"], [{"studentId": "a", "from": "uncertain", "to": "present"}])
        request = table.update_item.call_args.kwargs
        self.assertIn("if_not_exists", request["UpdateExpression"])
        self.assertIn("confirmDigest = :digest", request["ConditionExpression"])
        self.assertEqual(request["ExpressionAttributeValues"][":audit"]["actor"], "actor")
