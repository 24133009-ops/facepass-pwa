"""
Student face enrollment handler.
Security & Privacy Mandates:
1. Enforces teacher class ownership (403 Forbidden).
2. Generates presigned POST strictly under server-controlled prefix: enrollments/{teacherId}/{classId}/
3. Validates that incoming s3Key strictly belongs to the teacher's class prefix (Prevents path tampering).
4. Enforces content-length-range <= 5MB and Content-Type: image/jpeg.
5. Requires explicit student consent timestamp before indexing.
6. Validates single-face quality.
7. Indexes face into Rekognition collection.
8. ALWAYS PURGES raw photo from S3 in a finally block (even upon quality rejection or index error).
"""
import json
import os
import re
import uuid
from datetime import datetime
from botocore.exceptions import ClientError
import boto3
from botocore.config import Config
from common.responses import success, error
from common.auth import get_teacher_id, verify_class_ownership
from common.log_utils import log_error
from common import dynamodb as db
from common import rekognition as rek

AWS_REGION = os.environ.get("AWS_REGION", "ap-southeast-1")
s3 = boto3.client(
    "s3",
    region_name=AWS_REGION,
    endpoint_url=f"https://s3.{AWS_REGION}.amazonaws.com",
    config=Config(region_name=AWS_REGION, signature_version="s3v4")
)
PHOTO_BUCKET = os.environ.get("PHOTO_BUCKET", "")

def get_expected_prefix(teacher_id: str, class_id: str) -> str:
    safe_teacher = "".join(c if c.isalnum() or c in "-_." else "_" for c in teacher_id)
    return f"enrollments/{safe_teacher}/{class_id}/"

def finalize_photos(body, prefix, student_id, class_id, collection_id, student_info, bucket, context):
    legacy_key = f"{prefix}{student_id}.jpg"
    batch = "s3Keys" in body
    if batch and "s3Key" in body:
        return error("Chỉ gửi một trong hai trường s3Key và s3Keys.", 400)
    keys = body["s3Keys"] if batch else [body.get("s3Key", legacy_key)]
    if (not isinstance(keys, list) or not 1 <= len(keys) <= 3
            or not all(isinstance(key, str) for key in keys) or len(set(keys)) != len(keys)):
        return error("Cần từ 1 đến 3 khóa ảnh khác nhau.", 400)
    pattern = re.escape(f"{prefix}{student_id}/") + r"[0-9a-f]{32}\.jpg"
    if any(key != legacy_key and not re.fullmatch(pattern, key) for key in keys):
        return error("Khóa ảnh không thuộc phạm vi sinh viên và lớp được phép.", 403)

    consent_at = body.get("consentAt")
    consent_valid = False
    if body.get("consentAgreed") is True and isinstance(consent_at, str):
        try:
            consent_valid = datetime.fromisoformat(consent_at.replace("Z", "+00:00")).tzinfo is not None
        except ValueError:
            pass
    if not consent_valid:
        return error("Cần sự đồng ý và thời điểm xác nhận có múi giờ trước khi đăng ký.", 403)

    face_ids = student_info.get("faceIds", [])
    results = []
    for number, key in enumerate(keys, 1):
        result = {"photo": number, "registered": False}
        try:
            obj = s3.get_object(Bucket=bucket, Key=key)
            ids, reason = rek.index_student_face(collection_id, student_id, obj["Body"].read())
            if reason or not ids:
                result.update(error=reason or "Ảnh chưa lập được chỉ mục.", status=400)
            else:
                face_ids = db.add_student_face(class_id, student_id, ids[0], consent_at)
                result["registered"] = True
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            if code in ("NoSuchKey", "NotFound", "404"):
                result.update(error="Không tìm thấy ảnh tải lên.", status=404)
            elif code == "InvalidImageFormatException":
                result.update(error="Định dạng ảnh không hợp lệ.", status=400)
            else:
                log_error("ENROLLMENT_PHOTO_ERROR", exc, context)
                result.update(error="Không thể xác nhận lưu ảnh. Hãy thử lại với cùng ảnh.", status=503)
        except Exception as exc:
            log_error("ENROLLMENT_PHOTO_ERROR", exc, context)
            result.update(error="Không thể xác nhận lưu ảnh. Hãy thử lại với cùng ảnh.", status=503)
        finally:
            try:
                s3.delete_object(Bucket=bucket, Key=key)
                result["rawPhotoPurged"] = True
            except Exception as exc:
                log_error("ENROLLMENT_S3_PURGE_WARN", exc, context)
                result["rawPhotoPurged"] = False
        results.append(result)

    count = sum(item["registered"] for item in results)
    response = {
        "message": f"Đã đăng ký {count}/{len(keys)} ảnh.",
        "faceIds": face_ids,
        "rawPhotoPurged": all(item["rawPhotoPurged"] for item in results),
        "registeredCount": count,
        "photoResults": results,
    }
    if count == 0:
        response["error"] = results[0]["error"]
        return success(response, max(item["status"] for item in results))
    return success(response)


def lambda_handler(event, context):
    http = event.get("requestContext", {}).get("http", {})
    http_method = http.get("method", "")
    path_params = event.get("pathParameters", {}) or {}
    class_id = path_params.get("classId")
    student_id = path_params.get("studentId")

    if not class_id or not student_id:
        return error("Thiếu classId hoặc studentId", 400)

    # 1. Enforce class ownership by teacher (Return 403 Forbidden if mismatched)
    teacher_id = get_teacher_id(event)
    is_owner, class_info = verify_class_ownership(teacher_id, class_id)
    if not is_owner:
        return error("Bạn không có quyền truy cập hoặc lớp học không tồn tại", 403)

    collection_id = class_info.get("collectionId", f"facepass-{class_id}")
    student_info = db.get_student(class_id, student_id)
    if not student_info:
        return error("Không tìm thấy sinh viên", 404)

    expected_prefix = get_expected_prefix(teacher_id, class_id)

    try:
        bucket_name = os.environ.get("PHOTO_BUCKET") or PHOTO_BUCKET
        # 1. GET Presigned POST Upload URL with strict constraints (<=5MB, image/jpeg, prefix-scoped)
        if http_method == "GET":
            s3_key = f"{expected_prefix}{student_id}/{uuid.uuid4().hex}.jpg"
            presigned_post = s3.generate_presigned_post(
                Bucket=bucket_name,
                Key=s3_key,
                Fields={
                    "Content-Type": "image/jpeg"
                },
                Conditions=[
                    ["content-length-range", 1000, 5242880], # Max 5MB (1KB - 5MB)
                    {"Content-Type": "image/jpeg"},
                    ["starts-with", "$key", expected_prefix]
                ],
                ExpiresIn=300 # Valid for 5 minutes
            )
            return success({
                "presignedPost": presigned_post,
                "s3Key": s3_key
            })

        # 2. POST Finalize Enrollment
        elif http_method == "POST":
            try:
                body = json.loads(event.get("body") or "{}")
            except (TypeError, ValueError):
                return error("Nội dung JSON không hợp lệ.", 400)
            if not isinstance(body, dict):
                return error("Nội dung đăng ký phải là một đối tượng.", 400)
            return finalize_photos(body, expected_prefix, student_id, class_id,
                                   collection_id, student_info, bucket_name, context)

        return error(f"Unsupported method {http_method}", 405)

    except Exception as e:
        log_error("ENROLLMENT_ERROR", e, context)
        return error(str(e), 500)
