"""Teacher-authorized enrollment with consent receipts and compensating cleanup."""
import json
import os
import uuid
import hashlib
import boto3
from botocore.config import Config
from common.responses import success, error
from common.auth import get_teacher_id, verify_class_ownership
from common.log_utils import log_error
from common.operations import (RequestError, identifier, image_keys, validate_consent,
                               purge_photos, require_time)
from common import dynamodb as db
from common import rekognition as rek
from common.images import read_jpeg

AWS_REGION = os.environ.get("AWS_REGION", "ap-southeast-1")
s3 = boto3.client("s3", region_name=AWS_REGION,
    endpoint_url=f"https://s3.{AWS_REGION}.amazonaws.com",
    config=Config(region_name=AWS_REGION, signature_version="s3v4", connect_timeout=2,
                  read_timeout=4, retries={"total_max_attempts": 1}))
PHOTO_BUCKET = os.environ.get("PHOTO_BUCKET", "")


def get_expected_prefix(teacher_id: str, class_id: str) -> str:
    safe_teacher = "".join(c if c.isalnum() or c in "-_." else "_" for c in teacher_id)
    return f"enrollments/{safe_teacher}/{class_id}/"


def lambda_handler(event, context):
    method = event.get("requestContext", {}).get("http", {}).get("method", "")
    params = event.get("pathParameters") or {}
    class_id, student_id = params.get("classId"), params.get("studentId")
    if not class_id or not student_id:
        return error("Thiếu classId hoặc studentId", 400)
    try:
        teacher_id = get_teacher_id(event)
        owner, class_info = verify_class_ownership(teacher_id, class_id)
        if not owner:
            return error("Bạn không có quyền truy cập hoặc lớp học không tồn tại", 403)
        student = db.get_student(class_id, student_id)
        if not student:
            return error("Không tìm thấy sinh viên", 404)
        if student.get("dataState"):
            return error("Hồ sơ đang được xóa; không thể đăng ký khuôn mặt", 409)
        prefix = get_expected_prefix(teacher_id, class_id)
        bucket = os.environ.get("PHOTO_BUCKET") or PHOTO_BUCKET
        collection = class_info.get("collectionId", f"facepass-{class_id}")
        if method == "GET":
            query = event.get("queryStringParameters") or {}
            operation_id = identifier(query.get("operationId", str(uuid.uuid4())))
            index = query.get("sampleIndex", "0")
            if index not in ("0", "1", "2"):
                raise RequestError("Chỉ được đăng ký tối đa 3 ảnh")
            key = f"{prefix}{student_id}/{operation_id}/{index}.jpg"
            post = s3.generate_presigned_post(Bucket=bucket, Key=key,
                Fields={"Content-Type": "image/jpeg"},
                Conditions=[["content-length-range", 1000, 5242880],
                    {"Content-Type": "image/jpeg"}, ["starts-with", "$key", prefix]], ExpiresIn=300)
            return success({"presignedPost": post, "s3Key": key, "operationId": operation_id})
        if method != "POST":
            return error("Unsupported method", 405)
        body = json.loads(event.get("body") or "{}")
        consent = validate_consent(body)
        consent["consentRecordedBy"] = teacher_id
        # Single-image callers can still finalize the key returned by GET.
        supplied_key = body.get("s3Key")
        inferred = None
        if isinstance(supplied_key, str) and supplied_key.startswith(f"{prefix}{student_id}/"):
            parts = supplied_key[len(f"{prefix}{student_id}/"):].split("/")
            if len(parts) == 2:
                inferred = parts[0]
        operation_id = identifier(body.get("operationId") or inferred or str(uuid.uuid4()))
        keys = image_keys(body, f"{prefix}{student_id}/", operation_id, 3,
                          legacy_key=f"{prefix}{student_id}.jpg")
        if "s3Keys" in body and len(keys) < 2:
            raise RequestError("Cần tối thiểu 2 ảnh mẫu")
        digest = hashlib.sha256(json.dumps(sorted(keys)).encode()).hexdigest()
        if student.get("enrollmentOperation") == operation_id:
            if student.get("enrollmentState") == "ready" and student.get("enrollmentResult"):
                result = student["enrollmentResult"]
                if result.get("requestDigest") != digest:
                    raise RequestError("Mã thao tác đã dùng cho bộ ảnh khác", 409)
                # A client may have uploaded again before retrying this POST.
                return success({**result, "rawPhotoPurged": purge_photos(s3, bucket, keys, log_error, context)})
            raise RequestError("Thao tác đang xử lý hoặc cần đối soát; không tự động index lại", 409)
        if len(student.get("faceIds", [])) + len(keys) > 9:
            raise RequestError("Đã đạt giới hạn mẫu; cần thu hồi dữ liệu cũ trước khi đăng ký lại", 409)
        locked_student = db.begin_enrollment(class_id, student_id, operation_id, consent)
        if not locked_student:
            raise RequestError("Sinh viên đang được xử lý; vui lòng thử lại sau", 409)
        if isinstance(locked_student, dict):
            student = locked_student
        indexed = []
        index_in_flight = False
        committed = False
        try:
            if len(student.get("faceIds", [])) + len(keys) > 9:
                raise RequestError("Đã đạt giới hạn mẫu; cần thu hồi dữ liệu cũ trước khi đăng ký lại", 409)
            for key in keys:
                require_time(context, 8000)
                image = read_jpeg(s3.get_object(Bucket=bucket, Key=key))
                index_in_flight = True
                try:
                    faces, message = rek.index_student_face(collection, student_id, image)
                except RequestError:
                    index_in_flight = False  # Known pre-index rejection, not an ambiguous mutation.
                    raise
                index_in_flight = False
                indexed.extend(faces)
                db.checkpoint_enrollment(class_id, student_id, operation_id, indexed)
                if message or not faces:
                    raise RequestError(message or "Không index được ảnh mẫu")
            all_faces = list(dict.fromkeys(student.get("faceIds", []) + indexed))
            purged = purge_photos(s3, bucket, keys, log_error, context)
            result = {"message": f"Đã đăng ký {len(keys)} ảnh mẫu", "faceIds": all_faces,
                      "rawPhotoPurged": purged, "requestDigest": digest, "registeredCount": len(keys),
                      "photoResults": [{"photo": index + 1, "registered": True, "rawPhotoPurged": purged}
                                       for index in range(len(keys))]}
            # An ambiguous DynamoDB write must not trigger deletion of committed vectors.
            committed = True
            db.finish_enrollment(class_id, student_id, operation_id, all_faces, consent, result)
            return success(result)
        except Exception:
            # An IndexFaces/commit timeout may have succeeded remotely. Preserve the
            # operation for manual reconciliation rather than retry and create orphans.
            reconcile = index_in_flight or committed
            if not reconcile and indexed:
                reconcile = not rek.delete_student_faces_from_collection(collection, indexed)
            if not committed:
                db.fail_enrollment(class_id, student_id, operation_id, reconcile)
            raise
        finally:
            purge_photos(s3, bucket, keys, log_error, context)
    except RequestError as exc:
        return error(str(exc), exc.status)
    except (ValueError, TypeError, AttributeError):
        return error("Dữ liệu yêu cầu không hợp lệ", 400)
    except Exception as exc:
        log_error("ENROLLMENT_ERROR", exc, context)
        return error("Dịch vụ đăng ký tạm thời gặp lỗi; vui lòng kiểm tra lại trạng thái trước khi thử lại", 503)
