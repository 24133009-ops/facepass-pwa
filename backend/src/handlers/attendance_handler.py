"""
Attendance scan, manual review confirmation, Gmail SMTP email dispatch, and CSV export.
Key Technical Implementations:
1. Enforces teacher class ownership (403 Forbidden).
2. Generates presigned POST with content-length-range <= 5MB and Content-Type image/jpeg.
3. Detects and crops each face using Pillow with +20% padding.
4. SearchFacesByImage for each cropped face.
5. Groups into Present (>=90%), Uncertain (80-90%), Absent, and Unknowns.
6. Deduplicates by studentId.
7. Confirmation rule: BLOCKS confirmation if any student is still in 'Uncertain' group.
8. Anti-duplicate check: Prevents repeated email sending with per-student checkpointing and conditional lock.
9. On confirm: sends absence email warnings to absent students via Gmail SMTP and locks session.
"""
import json
import os
import uuid
import csv
import io
import boto3
from botocore.config import Config
from datetime import datetime, timedelta, timezone
from common.responses import success, error
from common.auth import get_teacher_id, verify_class_ownership
from common.log_utils import log_error
from common import dynamodb as db
from common import rekognition as rek
from common import mailer
from common import attendance as service
from common.operations import RequestError, identifier, session_time_label

AWS_REGION = os.environ.get("AWS_REGION", "ap-southeast-1")
s3 = boto3.client(
    "s3",
    region_name=AWS_REGION,
    endpoint_url=f"https://s3.{AWS_REGION}.amazonaws.com",
    config=Config(region_name=AWS_REGION, signature_version="s3v4", connect_timeout=2,
                  read_timeout=4, retries={"total_max_attempts": 1})
)
PHOTO_BUCKET = os.environ.get("PHOTO_BUCKET", "")

def get_expected_prefix(teacher_id: str, class_id: str) -> str:
    safe_teacher = "".join(c if c.isalnum() or c in "-_." else "_" for c in teacher_id)
    return f"attendance/{safe_teacher}/{class_id}/"

def lambda_handler(event, context):
    http = event.get("requestContext", {}).get("http", {})
    http_method = http.get("method", "")
    path = event.get("rawPath", "")
    path_params = event.get("pathParameters", {}) or {}
    class_id = path_params.get("classId")
    session_id = path_params.get("sessionId")

    if not class_id:
        return error("Thiếu classId", 400)

    # 1. Enforce class ownership by teacher (Return 403 Forbidden if mismatched)
    teacher_id = get_teacher_id(event)
    is_owner, class_info = verify_class_ownership(teacher_id, class_id)
    if not is_owner:
        return error("Bạn không có quyền truy cập hoặc lớp học không tồn tại", 403)

    collection_id = class_info.get("collectionId", f"facepass-{class_id}")
    class_name = class_info.get("name", "Lớp học")

    try:
        bucket_name = os.environ.get("PHOTO_BUCKET") or PHOTO_BUCKET
        expected_prefix = get_expected_prefix(teacher_id, class_id)

        # 1. GET Presigned POST Upload URL for Group Photo (<=5MB, image/jpeg)
        if path.endswith("/upload-url") and http_method == "GET":
            query = event.get("queryStringParameters") or {}
            sess_uuid = identifier(query.get("sessionId", str(uuid.uuid4())))
            index = query.get("sampleIndex", "0")
            if index not in ("0", "1", "2", "3"):
                raise RequestError("Chỉ được quét tối đa 4 ảnh")
            s3_key = f"{expected_prefix}{sess_uuid}/{index}.jpg"
            presigned_post = s3.generate_presigned_post(
                Bucket=bucket_name,
                Key=s3_key,
                Fields={
                    "Content-Type": "image/jpeg"
                },
                Conditions=[
                    ["content-length-range", 1000, 5242880], # Max 5MB
                    {"Content-Type": "image/jpeg"},
                    ["starts-with", "$key", expected_prefix]
                ],
                ExpiresIn=300
            )
            return success({
                "presignedPost": presigned_post,
                "s3Key": s3_key,
                "sessionId": sess_uuid
            })

        # 2. POST Scan Attendance Group Photo
        elif path.endswith("/scan") and http_method == "POST":
            body = json.loads(event.get("body", "{}"))
            if os.environ.get("ATTENDANCE_ASYNC", "false").lower() == "true":
                result, status = service.enqueue_scan(body, class_id, class_info, teacher_id,
                    expected_prefix, s3, bucket_name)
                return success(result, status)
            return success(service.scan(body, class_id, class_info, expected_prefix, s3, bucket_name, context))

        elif path.endswith("/result") and http_method == "GET" and session_id:
            session = db.get_session(class_id, session_id)
            if not session:
                return error("Không tìm thấy lượt quét thuộc lớp này", 404)
            if session.get("status") == "scan_failed":
                return error("Quét nhận diện thất bại; không kết luận sinh viên vắng. Vui lòng chụp lại.", 422)
            if session.get("scanResult"):
                return success(session["scanResult"])
            return success({"sessionId": session_id, "status": session.get("status", "queued")}, 202)

        # 3. POST Confirm Attendance & Dispatch Emails via Gmail SMTP
        elif "/confirm" in path and http_method == "POST":
            if not session_id:
                return error("Thiếu sessionId", 400)

            body = json.loads(event.get("body") or "{}")
            return success(service.confirm(body, class_id, session_id, class_info, teacher_id, context))

        # 4. POST Retry Absence Email for a Student
        elif "/retry-email" in path and http_method == "POST":
            if not session_id:
                return error("Thiếu sessionId", 400)

            # Verify session belongs to class
            session_info = db.get_session(class_id, session_id)
            if not session_info:
                return error("Không tìm thấy buổi học thuộc lớp này", 404)
            if session_info.get("status") != "confirmed":
                return error("Chỉ gửi email sau khi điểm danh đã được xác nhận", 409)

            body = json.loads(event.get("body", "{}"))
            student_id = body.get("studentId")
            if not student_id:
                return error("Thiếu studentId", 400)

            records = db.get_session_attendance(session_id)
            target = next((r for r in records if r.get("studentId") == student_id), None)
            if not target:
                return error("Không tìm thấy thông tin sinh viên trong buổi học này", 404)

            if target.get("status") != "absent":
                return error("Sinh viên có mặt, không cần gửi cảnh báo vắng", 400)

            # Strictly only allow retrying if not already sent
            if target.get("emailStatus") == "sent":
                return error("Email cho sinh viên này đã được gửi thành công trước đó, không thể gửi lại", 400)

            # Check if processing and lock is not expired (< 120s)
            if target.get("emailStatus") == "processing":
                locked_at_str = target.get("lockedAt")
                if locked_at_str:
                    try:
                        locked_time = datetime.fromisoformat(locked_at_str)
                        if locked_time.tzinfo is None:
                            locked_time = locked_time.replace(tzinfo=timezone.utc)
                        if datetime.now(timezone.utc) - locked_time < timedelta(seconds=120):
                            return error("Email đang được xử lý gửi, vui lòng đợi hết thời hạn khóa (120 giây) trước khi thử lại", 409)
                    except Exception:
                        pass

            if target.get("emailStatus") == "delivery_unknown":
                return error("Cần kiểm tra hộp thư và đối soát lần gửi chưa rõ kết quả trước khi gửi lại", 409)

            if target.get("emailStatus") not in ("failed", "processing", "pending"):
                return error("Chỉ có thể gửi lại email cho sinh viên có trạng thái gửi thất bại (failed) hoặc quá hạn khóa", 400)

            # Resolve the recipient from the current authorized roster.
            student = db.get_student(class_id, student_id)
            if not student or student.get("dataState"):
                return error("Hồ sơ sinh viên đã xóa hoặc đang được xóa; không gửi email", 409)
            acquired = db.acquire_student_email_lock(session_id, student_id)
            if not acquired:
                return error("Không thể giành khóa gửi email: đang có tiến trình khác xử lý", 409)
            email = student.get("email", "").strip()
            name = student.get("fullName", student_id)
            session_time_str = session_time_label(session_info.get("startedAt", ""))
            now_iso = datetime.now(timezone.utc).isoformat()

            if not email or "@" not in email:
                err_msg = "Email sinh viên không hợp lệ hoặc bị trống"
                db.update_attendance_email_status(session_id, student_id, "failed", err_msg, None)
                return error(err_msg, 400)

            try:
                ok, err_msg = mailer.send_absence_warning(
                    student_email=email,
                    student_name=name,
                    student_id=student_id,
                    class_name=class_name,
                    session_time=session_time_str
                )
            except mailer.DeliveryUncertain:
                db.update_attendance_email_status(session_id, student_id, "delivery_unknown",
                    "SMTP bị ngắt; cần kiểm tra hộp thư trước khi gửi lại", None)
                return error("Chưa rõ kết quả gửi; cần đối soát hộp thư", 409)
            except Exception as e:
                ok = False
                log_error("RETRY_EMAIL_ERROR", e, context)
                err_msg = "Dịch vụ email tạm thời gặp lỗi"

            if ok:
                db.update_attendance_email_status(session_id, student_id, "sent", None, now_iso)
                return success({
                    "message": f"Đã gửi lại email thành công cho sinh viên {name}",
                    "studentId": student_id,
                    "emailStatus": "sent",
                    "emailSentAt": now_iso
                })
            else:
                err_reason = err_msg or "Lỗi kết nối máy chủ gửi mail"
                db.update_attendance_email_status(session_id, student_id, "failed", err_reason, None)
                return error(f"Gửi lại thất bại: {err_reason}", 502)

        # 5. GET Export Attendance to CSV
        elif "/export" in path and http_method == "GET":
            if not session_id:
                return error("Thiếu sessionId", 400)
            session = db.get_session(class_id, session_id)
            if not session:
                return error("Không tìm thấy buổi học thuộc lớp này", 404)
            if session.get("status") != "confirmed":
                return error("Chỉ xuất báo cáo chính thức sau khi xác nhận điểm danh", 409)

            records = db.get_session_attendance(session_id)
            output = io.StringIO()
            output.write("\ufeff")
            writer = csv.writer(output)
            writer.writerow(["MSSV", "Ho va Ten", "Email", "Trang Thai", "Do Tuong Dong", "Xac Nhan Boi", "Thoi Gian"])
            for r in records:
                st_id = r.get("studentId", "")
                name = r.get("fullName", "")
                email = r.get("email", "")
                st = r.get("status", "")
                sim = r.get("similarity", "0")
                conf_by = r.get("confirmedBy", "")
                ts = r.get("updatedAt", "")
                cells = [str(value) for value in (st_id, name, email, st, f"{sim}%", conf_by, ts)]
                writer.writerow(["'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r", "\n"))
                                  else value for value in cells])

            return success({
                "sessionId": session_id,
                "csv": output.getvalue()
            })

        # 6. GET All Sessions of a Class for Attendance History
        elif (path.endswith("/sessions") or "/sessions" in path) and http_method == "GET" and not session_id:
            sessions = db.get_sessions_by_class(class_id)
            session_list = []
            for s in sessions:
                s_id = s.get("sessionId")
                recs = db.get_session_attendance(s_id)
                if not recs and s.get("status") == "draft":
                    scanned = s.get("scanResult", {})
                    recs = [r for group in ("present", "uncertain", "absent") for r in scanned.get(group, [])]
                present_c = sum(1 for r in recs if r.get("status") == "present")
                absent_c = sum(1 for r in recs if r.get("status") == "absent")
                session_list.append({
                    "sessionId": s_id,
                    "classId": class_id,
                    "className": class_name,
                    "startedAt": s.get("startedAt", ""),
                    "status": s.get("status", "draft"),
                    "totalStudents": len(recs),
                    "presentCount": present_c,
                    "absentCount": absent_c,
                    "emailsSentAt": s.get("emailsSentAt"),
                    "records": recs
                })
            session_list.sort(key=lambda x: x.get("startedAt", ""), reverse=True)
            return success({"sessions": session_list})

        return error(f"Unsupported path or method {http_method} {path}", 404)

    except RequestError as exc:
        return error(str(exc), exc.status)
    except (ValueError, TypeError, AttributeError):
        return error("Dữ liệu yêu cầu không hợp lệ", 400)
    except Exception as e:
        log_error("ATTENDANCE_ERROR", e, context)
        return error("Dịch vụ điểm danh tạm thời gặp lỗi; không kết luận sinh viên vắng. Vui lòng thử lại.", 503)
