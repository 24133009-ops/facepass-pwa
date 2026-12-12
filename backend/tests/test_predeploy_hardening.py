"""Fault injection for the real service functions; no AWS/SMTP calls are allowed."""
import io
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
import unittest
from jpeg_fixture import JPEG, FACE
from contextlib import ExitStack
from unittest.mock import MagicMock, patch
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
os.environ.setdefault("AWS_EC2_METADATA_DISABLED", "true")
from common import attendance, dynamodb as db, rekognition as rek, mailer
from common.operations import RequestError, session_time_label
from handlers import attendance_handler, enrollment_handler, students_handler


def conflict():
    return ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")


class HardeningCase(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)

    def mock(self, target, **kwargs):
        return self.stack.enter_context(patch(target, **kwargs))


class TestScan(HardeningCase):
    def setUp(self):
        super().setUp()
        self.claim = self.mock("common.dynamodb.claim_scan", return_value=True)
        self.finish = self.mock("common.dynamodb.finish_scan")
        self.fail = self.mock("common.dynamodb.fail_scan")
        self.mock("common.dynamodb.get_students_by_class", return_value=[
            {"studentId": "s1", "faceIds": ["f1"]}, {"studentId": "s2", "faceIds": []}])
        self.detect = self.mock("common.rekognition.detect_and_crop_all_faces", return_value=[
            {"croppedBytes": b"face", "boundingBox": {}, "confidence": 99}])
        self.search = self.mock("common.rekognition.search_face_in_collection",
                               return_value={"studentId": "s1", "faceId": "f1", "similarity": 94})
        self.s3 = MagicMock()
        self.s3.get_object.side_effect = lambda **kwargs: {"ContentType": "image/jpeg", "Body": io.BytesIO(JPEG)}
        self.keys = ["attendance/t/c/op/0.jpg", "attendance/t/c/op/1.jpg"]
        self.body = {"sessionId": "op", "s3Keys": self.keys}

    def scan(self, context=None):
        return attendance.scan(self.body, "c", {}, "attendance/t/c/", self.s3, "bucket", context)

    def test_all_photos_processed_and_highest_similarity_retained(self):
        self.search.side_effect = [{"studentId": "s1", "faceId": "f1", "similarity": 84}, {"studentId": "s1", "faceId": "f1", "similarity": 97}]
        result = self.scan()
        self.assertEqual(self.detect.call_count, 2)
        self.assertEqual(result["photoCount"], 2)
        self.assertEqual(result["present"][0]["similarity"], 97)
        self.assertEqual(len(result["present"]), 1)
        self.assertEqual(result["uncertain"][0]["studentId"], "s2")
        self.assertEqual(result["absent"], [])
        self.assertTrue(result["rawPhotoPurged"])

    def test_search_outage_fails_whole_scan_without_absence_result(self):
        self.search.side_effect = TimeoutError("sensitive AWS details")
        with self.assertRaises(TimeoutError):
            self.scan()
        self.finish.assert_not_called()
        self.fail.assert_called_once_with("c", str(uuid.uuid5(uuid.NAMESPACE_URL, "facepass:1:c:op")))
        self.assertEqual({call.kwargs["Key"] for call in self.s3.delete_object.call_args_list}, set(self.keys))

    def test_empty_image_does_not_create_all_absent(self):
        self.detect.return_value = []
        with self.assertRaises(RequestError) as caught:
            self.scan()
        self.assertEqual(caught.exception.status, 422)
        self.finish.assert_not_called()

    def test_partial_second_photo_failure_discards_first_photo_matches(self):
        self.detect.side_effect = [self.detect.return_value, RuntimeError("AWS unavailable")]
        with self.assertRaises(RuntimeError):
            self.scan()
        self.finish.assert_not_called()

    def test_other_session_key_blocked_before_io(self):
        self.body["s3Keys"] = ["attendance/t/c/other/0.jpg"]
        with self.assertRaises(RequestError) as caught:
            self.scan()
        self.assertEqual(caught.exception.status, 403)
        self.claim.assert_not_called()
        self.s3.get_object.assert_not_called()

    def test_duplicate_photo_keys_rejected(self):
        self.body["s3Keys"] = self.keys[:1] * 2
        with self.assertRaises(RequestError):
            self.scan()

    def test_same_upload_id_in_another_class_has_a_different_attendance_partition(self):
        first = self.scan()["sessionId"]
        second = attendance.scan(self.body, "other", {}, "attendance/t/c/", self.s3, "bucket", None)["sessionId"]
        self.assertNotEqual(first, second)

    def test_time_budget_abort_does_not_save_partial_result(self):
        context = MagicMock()
        context.get_remaining_time_in_millis.return_value = 1000
        with self.assertRaises(RequestError) as caught:
            self.scan(context)
        self.assertEqual(caught.exception.status, 503)
        self.finish.assert_not_called()

    def test_cached_result_retry_does_not_call_rekognition_or_s3(self):
        first = self.scan()
        manifest = self.claim.call_args.args[2]
        self.claim.return_value = False
        self.mock("common.dynamodb.get_session", return_value={"manifest": manifest, "scanResult": first})
        self.s3.reset_mock()
        self.search.reset_mock()
        self.assertEqual(self.scan(), first)
        self.s3.get_object.assert_not_called()
        self.search.assert_not_called()

    def test_cleanup_failure_is_reported_truthfully(self):
        self.s3.delete_object.side_effect = RuntimeError("denied")
        self.assertFalse(self.scan()["rawPhotoPurged"])


class TestEnrollment(HardeningCase):
    def setUp(self):
        super().setUp()
        self.mock("handlers.enrollment_handler.verify_class_ownership", return_value=(True, {}))
        self.student = self.mock("common.dynamodb.get_student", return_value={"studentId": "s1", "faceIds": []})
        self.begin = self.mock("common.dynamodb.begin_enrollment", return_value=True)
        self.checkpoint = self.mock("common.dynamodb.checkpoint_enrollment")
        self.finish = self.mock("common.dynamodb.finish_enrollment")
        self.fail = self.mock("common.dynamodb.fail_enrollment")
        self.index = self.mock("common.rekognition.index_student_face", side_effect=[(["f1"], ""), (["f2"], "")])
        self.rollback = self.mock("common.rekognition.delete_student_faces_from_collection", return_value=True)
        self.s3 = self.mock("handlers.enrollment_handler.s3")
        self.s3.get_object.side_effect = lambda **kwargs: {"ContentType": "image/jpeg", "Body": io.BytesIO(JPEG)}
        self.body = {"consentAgreed": True, "consentAt": "2026-11-01T12:00:00Z",
            "consentVersion": "2026-12-03", "operationId": "op",
            "s3Keys": [f"enrollments/t/c/s1/op/{index}.jpg" for index in range(2)]}

    def call(self):
        return enrollment_handler.lambda_handler({"requestContext": {"http": {"method": "POST"},
            "authorizer": {"jwt": {"claims": {"email": "t"}}}},
            "pathParameters": {"classId": "c", "studentId": "s1"}, "body": json.dumps(self.body)}, None)

    def test_real_batch_and_server_consent_receipt(self):
        response = self.call()
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(json.loads(response["body"])["faceIds"], ["f1", "f2"])
        self.assertEqual(self.index.call_count, 2)
        receipt = self.finish.call_args.args[4]
        self.assertEqual(receipt["consentRecordedBy"], "t")
        self.assertEqual(receipt["consentVersion"], "2026-12-03")
        self.assertNotEqual(receipt["consentAt"], receipt["consentClientAt"])

    def test_faces_added_by_previous_request_are_not_lost_after_stale_read(self):
        self.begin.return_value = {"studentId": "s1", "faceIds": ["concurrent-face"]}
        self.assertEqual(self.call()["statusCode"], 200)
        self.assertEqual(self.finish.call_args.args[3], ["concurrent-face", "f1", "f2"])

    def test_second_image_rejected_rolls_back_only_new_vectors(self):
        self.student.return_value["faceIds"] = ["existing"]
        self.index.side_effect = [(["f1"], ""), ([], "Ảnh quá mờ")]
        self.assertEqual(self.call()["statusCode"], 400)
        self.rollback.assert_called_once_with("facepass-c", ["f1"])
        self.finish.assert_not_called()
        self.fail.assert_called_with("c", "s1", "op", False)

    def test_ambiguous_index_timeout_requires_reconciliation(self):
        self.index.side_effect = TimeoutError("IndexFaces may have succeeded")
        self.assertEqual(self.call()["statusCode"], 503)
        self.fail.assert_called_with("c", "s1", "op", True)
        self.finish.assert_not_called()

    def test_ambiguous_commit_must_not_delete_potentially_committed_vectors(self):
        self.finish.side_effect = TimeoutError("DynamoDB write may have succeeded")
        self.assertEqual(self.call()["statusCode"], 503)
        self.rollback.assert_not_called()

    def test_foreign_student_key_blocked(self):
        self.body["s3Keys"][0] = "enrollments/t/c/s2/op/0.jpg"
        self.assertEqual(self.call()["statusCode"], 403)
        self.begin.assert_not_called()

    def test_consent_must_be_boolean_true_and_valid_timestamp(self):
        self.body["consentAgreed"] = "false"
        self.assertEqual(self.call()["statusCode"], 403)
        self.begin.assert_not_called()
        self.body["consentAgreed"] = True
        self.body["consentAt"] = "invalid"
        self.assertEqual(self.call()["statusCode"], 400)

    def test_stale_consent_version_blocked(self):
        self.body["consentVersion"] = "old"
        self.assertEqual(self.call()["statusCode"], 403)

    def test_completed_operation_is_idempotent(self):
        cached = {"faceIds": ["f1", "f2"], "rawPhotoPurged": True,
            "requestDigest": hashlib.sha256(json.dumps(sorted(self.body["s3Keys"])).encode()).hexdigest()}
        self.student.return_value.update(enrollmentOperation="op", enrollmentState="ready", enrollmentResult=cached)
        self.assertEqual(json.loads(self.call()["body"]), cached)
        self.begin.assert_not_called()
        self.index.assert_not_called()
        self.assertTrue(self.s3.delete_object.called)


class TestConfirm(HardeningCase):
    def setUp(self):
        super().setUp()
        self.session = self.mock("common.dynamodb.get_session", return_value={"status": "draft"})
        self.mock("common.dynamodb.get_students_by_class", return_value=[
            {"studentId": "s1", "fullName": "Canonical", "email": "safe@example.com"}])
        self.claim = self.mock("common.dynamodb.claim_confirmation", return_value=True)
        self.mock("common.dynamodb.record_confirmation_audit")
        self.save = self.mock("common.dynamodb.save_attendance_batch")
        self.mark = self.mock("common.dynamodb.mark_session_confirmed")
        self.mock("common.dynamodb.get_session_attendance", return_value=[])
        self.mock("common.dynamodb.acquire_student_email_lock", return_value=True)
        self.update = self.mock("common.dynamodb.update_attendance_email_status")
        self.mock("common.mailer.get_gmail_credentials", return_value=("sender@example.com", "dummy"))
        self.mock("common.mailer.create_smtp_connection", return_value=MagicMock())
        self.send = self.mock("common.mailer.send_absence_warning", return_value=(True, None))
        self.body = {"records": [{"studentId": "s1", "status": "absent", "email": "attacker@example.com"}]}

    def confirm(self, context=None):
        return attendance.confirm(self.body, "c", "session", {}, "teacher", context)

    def test_recipient_and_actor_are_from_server_not_client(self):
        self.confirm()
        self.assertEqual(self.send.call_args.kwargs["student_email"], "safe@example.com")
        self.assertEqual(self.save.call_args.args[1][0]["confirmedBy"], "teacher")

    def test_missing_or_duplicate_roster_rows_rejected_before_writes(self):
        self.body["records"] *= 2
        with self.assertRaises(RequestError):
            self.confirm()
        self.claim.assert_not_called()

    def test_losing_confirmation_lock_never_changes_rows_or_sends(self):
        self.claim.return_value = False
        with self.assertRaises(RequestError) as caught:
            self.confirm()
        self.assertEqual(caught.exception.status, 409)
        self.save.assert_not_called()
        self.send.assert_not_called()

    def test_failed_or_unfinished_scan_cannot_be_confirmed_as_absent(self):
        for status in ("queued", "scanning", "scan_failed"):
            with self.subTest(status=status):
                self.session.return_value = {"status": status}
                with self.assertRaises(RequestError) as caught:
                    self.confirm()
                self.assertEqual(caught.exception.status, 409)
        self.claim.assert_not_called()
        self.save.assert_not_called()
        self.mark.assert_not_called()
        self.send.assert_not_called()

    def test_two_parallel_confirmations_have_one_writer_and_sender(self):
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        claimed = False

        def conditional_claim(*args):
            nonlocal claimed
            barrier.wait(timeout=5)
            with lock:
                if claimed:
                    return False
                claimed = True
                return True

        self.claim.side_effect = conditional_claim

        def attempt():
            try:
                return self.confirm()["sessionStatus"]
            except RequestError as exc:
                return exc.status

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: attempt(), range(2)))
        self.assertCountEqual(outcomes, ["confirmed", 409])
        self.save.assert_called_once()
        self.send.assert_called_once()

    def test_already_confirmed_same_payload_returns_checkpoint_without_sending(self):
        self.confirm()
        digest = self.claim.call_args.args[2]
        self.session.return_value = {"status": "confirmed", "confirmDigest": digest}
        self.send.reset_mock()
        self.confirm()
        self.send.assert_not_called()

    def test_changed_payload_after_confirmation_rejected(self):
        self.session.return_value = {"status": "confirmed", "confirmDigest": "different"}
        with self.assertRaises(RequestError) as caught:
            self.confirm()
        self.assertEqual(caught.exception.status, 409)

    def test_little_time_saves_confirmation_and_leaves_pending_for_retry(self):
        context = MagicMock()
        context.get_remaining_time_in_millis.return_value = 5000
        result = self.confirm(context)
        self.assertEqual(result["sessionStatus"], "confirmed")
        self.assertEqual(result["emailsPending"], 1)
        self.send.assert_not_called()
        self.mark.assert_called_once()

    def test_uncertain_smtp_delivery_does_not_become_retryable_failure(self):
        self.send.side_effect = mailer.DeliveryUncertain()
        result = self.confirm()
        self.assertEqual(result["records"][0]["emailStatus"], "delivery_unknown")
        self.assertEqual(result["emailsDispatched"], 0)
        self.assertEqual(result["emailsPending"], 1)


class TestRepositoryAndPrivacy(HardeningCase):
    def test_session_time_uses_actual_session_in_vietnam_timezone(self):
        self.assertEqual(session_time_label("2026-12-03T01:30:00+00:00"), "08:30 ngày 03/12/2026 (UTC+7)")

    def test_successful_search_with_no_matches_remains_unknown(self):
        client = self.mock("common.rekognition.rekognition")
        client.search_faces_by_image.return_value = {"FaceMatches": []}
        self.assertIsNone(rek.search_face_in_collection("collection", b"image"))

    def test_mail_retry_cannot_notify_before_confirmation(self):
        self.mock("handlers.attendance_handler.verify_class_ownership", return_value=(True, {}))
        self.mock("common.dynamodb.get_session", return_value={"status": "confirming"})
        send = self.mock("common.mailer.send_absence_warning")
        response = attendance_handler.lambda_handler({"rawPath": "/api/classes/c/attendance/s/retry-email",
            "requestContext": {"http": {"method": "POST"}}, "pathParameters": {"classId": "c", "sessionId": "s"}}, None)
        self.assertEqual(response["statusCode"], 409)
        send.assert_not_called()

    def test_search_exception_propagates_instead_of_unknown(self):
        client = self.mock("common.rekognition.rekognition")
        client.search_faces_by_image.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            rek.search_face_in_collection("collection", b"image")

    def test_empty_index_result_is_rejection(self):
        client = self.mock("common.rekognition.rekognition")
        client.detect_faces.return_value = {"FaceDetails": [FACE]}
        client.index_faces.return_value = {"FaceRecords": []}
        client.search_faces_by_image.return_value = {"FaceMatches": []}
        faces, message = rek.index_student_face("collection", "student", JPEG)
        self.assertEqual(faces, [])
        self.assertTrue(message)

    def test_roster_creation_does_not_assert_consent_or_overwrite(self):
        table = self.mock("common.dynamodb.students_tbl")
        record = db.save_student("c", "s", "Name", "mail@example.com")
        self.assertIsNone(record["consentAt"])
        self.assertEqual(table.put_item.call_args.kwargs["ConditionExpression"], "attribute_not_exists(studentId)")

    def test_pagination_does_not_drop_second_page(self):
        table = self.mock("common.dynamodb.students_tbl")
        table.query.side_effect = [{"Items": [{"studentId": "s1"}], "LastEvaluatedKey": {"studentId": "s1"}},
                                   {"Items": [{"studentId": "s2"}]}]
        self.assertEqual(len(db.get_students_by_class("c")), 2)
        self.assertTrue(table.query.call_args.kwargs["ConsistentRead"])

    def test_initialize_never_overwrites_mail_checkpoint(self):
        table = self.mock("common.dynamodb.attendance_tbl")
        table.put_item.side_effect = conflict()
        db.save_attendance_batch("session", [{"studentId": "s1", "status": "absent"}])
        self.assertEqual(table.put_item.call_args.kwargs["ConditionExpression"], "attribute_not_exists(studentId)")

    def test_conditional_confirmation_has_fixed_digest_and_lease(self):
        table = self.mock("common.dynamodb.sessions_tbl")
        table.update_item.side_effect = conflict()
        self.assertFalse(db.claim_confirmation("c", "s", "digest"))
        condition = table.update_item.call_args.kwargs["ConditionExpression"]
        self.assertIn("confirmDigest = :digest", condition)
        self.assertIn("confirmLockedAt < :cutoff", condition)

    def test_enrollment_lock_returns_fresh_vectors_and_clears_old_receipt(self):
        table = self.mock("common.dynamodb.students_tbl")
        table.update_item.return_value = {"Attributes": {"faceIds": ["fresh"]}}
        self.assertEqual(db.begin_enrollment("c", "s", "op", {"consentAgreed": True})["faceIds"], ["fresh"])
        kwargs = table.update_item.call_args.kwargs
        self.assertEqual(kwargs["ReturnValues"], "ALL_NEW")
        self.assertIn("REMOVE enrollmentResult", kwargs["UpdateExpression"])
        self.assertIn("enrollmentConsent = :consent", kwargs["UpdateExpression"])

    def test_deletion_waits_for_inflight_enrollment(self):
        table = self.mock("common.dynamodb.students_tbl")
        table.update_item.side_effect = conflict()
        self.assertFalse(db.claim_student_deletion("c", "s"))
        self.assertIn("enrollmentState = :ready", table.update_item.call_args.kwargs["ConditionExpression"])

    def test_revoke_endpoint_keeps_roster_and_requires_vector_delete_first(self):
        self.mock("handlers.students_handler.verify_class_ownership", return_value=(True, {}))
        self.mock("common.dynamodb.get_student", return_value={"faceIds": ["face"]})
        self.mock("common.dynamodb.claim_student_deletion", return_value=True)
        erase = self.mock("common.rekognition.delete_student_faces_from_collection", return_value=True)
        revoke = self.mock("common.dynamodb.revoke_student_biometrics")
        delete = self.mock("common.dynamodb.delete_student")
        response = students_handler.lambda_handler({"requestContext": {"http": {"method": "DELETE"}},
            "pathParameters": {"classId": "c", "studentId": "s"},
            "queryStringParameters": {"biometricsOnly": "true"}}, None)
        self.assertEqual(response["statusCode"], 200)
        erase.assert_called_once()
        revoke.assert_called_once_with("c", "s")
        delete.assert_not_called()

    def test_operational_error_response_does_not_leak_aws_details(self):
        self.mock("handlers.attendance_handler.verify_class_ownership", return_value=(True, {}))
        self.mock("common.attendance.scan", side_effect=RuntimeError("SECRET_INTERNAL_BUCKET"))
        response = attendance_handler.lambda_handler({"rawPath": "/api/classes/c/attendance/scan",
            "requestContext": {"http": {"method": "POST"}}, "pathParameters": {"classId": "c"}, "body": "{}"}, None)
        self.assertEqual(response["statusCode"], 503)
        self.assertNotIn("SECRET_INTERNAL_BUCKET", response["body"])

    def export_event(self):
        return {"rawPath": "/api/classes/c/attendance/s/export", "requestContext": {"http": {"method": "GET"}},
                "pathParameters": {"classId": "c", "sessionId": "s"}}

    def test_export_verifies_session_belongs_to_class_before_reading_rows(self):
        self.mock("handlers.attendance_handler.verify_class_ownership", return_value=(True, {}))
        self.mock("common.dynamodb.get_session", return_value=None)
        rows = self.mock("common.dynamodb.get_session_attendance")
        self.assertEqual(attendance_handler.lambda_handler(self.export_event(), None)["statusCode"], 404)
        rows.assert_not_called()

    def test_backend_csv_has_bom_escaping_and_formula_protection(self):
        self.mock("handlers.attendance_handler.verify_class_ownership", return_value=(True, {}))
        self.mock("common.dynamodb.get_session", return_value={"status": "confirmed"})
        self.mock("common.dynamodb.get_session_attendance", return_value=[
            {"studentId": "=1+1", "fullName": 'Test,"Name"', "status": "present"}])
        response = attendance_handler.lambda_handler(self.export_event(), None)
        data = json.loads(response["body"])["csv"]
        self.assertTrue(data.startswith("\ufeff"))
        self.assertIn("'=1+1", data)
        self.assertIn('"Test,""Name"""', data)


if __name__ == "__main__":
    unittest.main()
