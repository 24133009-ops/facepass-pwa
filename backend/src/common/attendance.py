"""Attendance decisions and email delivery are separate, durable operations."""
import hashlib
import json
import uuid
from datetime import datetime, timezone
from common import dynamodb as db, rekognition as rek, mailer
from common.operations import (RequestError, identifier, image_keys, purge_photos, require_time, session_time_label)
from common.log_utils import log_error
from common.recognition_config import settings
from common.images import read_jpeg


def scoped_session_id(class_id, upload_id):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"facepass:{len(class_id)}:{class_id}:{upload_id}"))


def enqueue_scan(body, class_id, class_info, teacher_id, prefix, s3, bucket):
    upload_id = identifier(body.get("sessionId"))
    session_id = scoped_session_id(class_id, upload_id)
    keys = image_keys(body, prefix, upload_id, 4, legacy_key=f"{prefix}{upload_id}.jpg")
    manifest = hashlib.sha256(json.dumps(sorted(keys)).encode()).hexdigest()
    if not db.queue_scan(class_id, session_id, manifest, teacher_id):
        previous = db.get_session(class_id, session_id) or {}
        if previous.get("manifest") != manifest:
            raise RequestError("Mã buổi học đã dùng cho bộ ảnh khác", 409)
        if previous.get("scanResult"):
            return previous["scanResult"], 200
        if previous.get("status") == "scan_failed":
            raise RequestError("Lượt quét đã thất bại; vui lòng tạo lượt quét mới", 409)
        if previous.get("status") != "queued":
            return {"sessionId": session_id, "status": previous.get("status", "scanning")}, 202
    safe_teacher = "".join(c if c.isalnum() or c in "-_." else "_" for c in teacher_id)
    job_key = f"scan-jobs/{safe_teacher}/{class_id}/{upload_id}.json"
    # Only the API can write job manifests; presigned POSTs only accept JPEG photo keys.
    # Rewriting a queued manifest is safe and recovers an ambiguous PutObject timeout.
    s3.put_object(Bucket=bucket, Key=job_key, ContentType="application/json",
        Body=json.dumps({"classId": class_id, "teacherId": teacher_id, "sessionId": upload_id,
                         "s3Keys": keys}).encode("utf-8"))
    return {"sessionId": session_id, "status": "queued"}, 202


def scan(body, class_id, class_info, prefix, s3, bucket, context):
    upload_id = identifier(body.get("sessionId"))
    # Attendance's partition key is sessionId alone. Scope it to the class so a
    # caller reusing an upload id in another class can never read its attendance.
    session_id = scoped_session_id(class_id, upload_id)
    keys = image_keys(body, prefix, upload_id, 4, legacy_key=f"{prefix}{upload_id}.jpg")
    manifest = hashlib.sha256(json.dumps(sorted(keys)).encode()).hexdigest()
    if not db.claim_scan(class_id, session_id, manifest):
        previous = db.get_session(class_id, session_id) or {}
        if previous.get("manifest") == manifest and previous.get("scanResult"):
            return {**previous["scanResult"], "rawPhotoPurged": purge_photos(s3, bucket, keys, log_error, context)}
        raise RequestError("Buổi quét đang xử lý hoặc đã thất bại; kiểm tra lịch sử hoặc tạo lượt quét mới", 409)
    try:
        students = db.get_students_by_class(class_id)
        roster = {student["studentId"]: student for student in students}
        matches, unknowns = {}, []
        flags, flagged_students = [], set()
        face_count = 0
        for photo_index, key in enumerate(keys):
            require_time(context, 6000)
            image = read_jpeg(s3.get_object(Bucket=bucket, Key=key))
            faces = rek.detect_and_crop_all_faces(image, padding_ratio=0.20)
            if not faces:
                raise RequestError("Ảnh không có khuôn mặt; không lập danh sách vắng. Vui lòng chụp lại.", 422)
            face_count += len(faces)
            if face_count > 60:
                raise RequestError("Lượt quét vượt giới hạn 60 khuôn mặt; hãy chia nhóm nhỏ hơn", 422)
            photo_matches = {}
            for face_index, face in enumerate(faces):
                require_time(context, 4000)
                match = rek.search_face_in_collection(class_info.get("collectionId", f"facepass-{class_id}"),
                                                       face["croppedBytes"], threshold=settings.search)
                student = roster.get(match["studentId"]) if match else None
                if student and match.get("faceId") in student.get("faceIds", []) and not student.get("dataState"):
                    sid = match["studentId"]
                    reasons = []
                    if sid in photo_matches:
                        reasons.append("duplicate_identity_in_photo")
                    if match.get("ambiguous"):
                        reasons.append("ambiguous_identity")
                    if reasons:
                        candidates = {sid} | {candidate["studentId"] for candidate in match.get("candidates", [])
                                              if candidate["studentId"] in roster}
                        flagged_students.update(candidates)
                        flags.append({"id": f"{photo_index}:{face_index}", "photoIndex": photo_index,
                            "boundingBox": face["boundingBox"], "reasons": reasons, "studentIds": sorted(candidates)})
                    photo_matches[sid] = True
                    if sid not in matches or match["similarity"] > matches[sid]["similarity"]:
                        matches[sid] = {"studentId": sid, "fullName": student.get("fullName", sid),
                            "email": student.get("email", ""), "similarity": match["similarity"],
                            "boundingBox": face["boundingBox"], "photoIndex": photo_index}
                else:
                    unknowns.append({"boundingBox": face["boundingBox"],
                                     "confidence": face["confidence"], "photoIndex": photo_index})
        present, uncertain, absent = [], [], []
        for student in students:
            sid = student["studentId"]
            record = matches.get(sid, {"studentId": sid, "fullName": student.get("fullName", sid),
                "email": student.get("email", ""), "similarity": 0, "boundingBox": None})
            if sid in flagged_students:
                status = "uncertain"
                record["reviewReason"] = "Nghi vấn trùng mặt/nhận dạng gần nhau; cần duyệt ảnh"
            elif sid in matches:
                status = "present" if record["similarity"] >= settings.present else "uncertain"
            elif not student.get("faceIds") or student.get("dataState"):
                status = "uncertain"  # No template is not evidence of absence.
                record["reviewReason"] = "Chưa có dữ liệu khuôn mặt hợp lệ; cần điểm danh thủ công"
            else:
                status = "absent"
            record["status"] = status
            {"present": present, "uncertain": uncertain, "absent": absent}[status].append(record)
        purged = purge_photos(s3, bucket, keys, log_error, context)
        result = {"sessionId": session_id, "classId": class_id,
            "className": class_info.get("name", "Lớp học"), "scannedAt": datetime.now(timezone.utc).isoformat(),
            "photoCount": len(keys), "rawPhotoPurged": purged,
            "summary": {"totalEnrolled": len(students), "presentCount": len(present),
                "uncertainCount": len(uncertain), "absentCount": len(absent), "unknownCount": len(unknowns)},
            "present": present, "uncertain": uncertain, "absent": absent, "unknowns": unknowns,
            "reviewFlags": flags}
        if len(json.dumps(result).encode()) > 300000:
            raise RequestError("Kết quả vượt dung lượng an toàn; hãy chia nhóm nhỏ hơn", 422)
        db.finish_scan(class_id, session_id, result)
        return result
    except Exception:
        db.fail_scan(class_id, session_id)
        raise
    finally:
        purge_photos(s3, bucket, keys, log_error, context)


def confirmation_result(session_id, records):
    sent = sum(record.get("emailStatus") == "sent" for record in records)
    failed = sum(record.get("emailStatus") == "failed" for record in records)
    pending = sum(record.get("emailStatus") in ("pending", "processing", "delivery_unknown") for record in records)
    return {"message": f"Đã xác nhận điểm danh. Email: {sent} đã gửi, {failed} lỗi, {pending} cần xử lý.",
            "sessionStatus": "confirmed", "emailsDispatched": sent, "emailsFailed": failed,
            "emailsPending": pending, "records": records, "sessionId": session_id}


def confirm(body, class_id, session_id, class_info, teacher_id, context):
    session = db.get_session(class_id, session_id)
    if not session:
        raise RequestError("Không tìm thấy buổi học", 404)
    if session.get("status") in ("queued", "scanning", "scan_failed"):
        raise RequestError("Chưa có kết quả quét hợp lệ; không thể chốt điểm danh từ lượt quét đang chạy hoặc đã lỗi", 409)
    # Preserve the safety of sessions confirmed by the old version.
    if session.get("status") == "confirmed" and not session.get("confirmDigest"):
        raise RequestError("Buổi học đã được xác nhận và đã gửi email cảnh báo trước đó.")
    records = body.get("records")
    if not isinstance(records, list) or not records or not all(isinstance(r, dict) for r in records):
        raise RequestError("Danh sách xác nhận không được để trống")
    students = {st["studentId"]: st for st in db.get_students_by_class(class_id)}
    seen = set()
    canonical = []
    scanned = session.get("scanResult", {})
    required_flags = {flag["id"] for flag in scanned.get("reviewFlags", [])}
    reviewed = body.get("reviewedFlags", [])
    if not isinstance(reviewed, list) or not all(isinstance(flag, str) for flag in reviewed):
        raise RequestError("Danh sách cờ đã duyệt không hợp lệ")
    if set(reviewed) != required_flags:
        raise RequestError("Giảng viên phải duyệt trực quan đủ các cờ nghi vấn trước khi chốt")
    scores = {r["studentId"]: r.get("similarity", 0)
              for group in ("present", "uncertain", "absent") for r in scanned.get(group, [])}
    for record in records:
        sid, status = record.get("studentId"), record.get("status")
        if not isinstance(sid, str) or sid not in students:
            raise RequestError("Sinh viên không thuộc danh sách lớp học này")
        if sid in seen:
            raise RequestError("Danh sách xác nhận chứa sinh viên trùng lặp")
        seen.add(sid)
        if status not in ("present", "absent", "uncertain"):
            raise RequestError("Trạng thái sinh viên không hợp lệ")
        if status == "uncertain":
            raise RequestError("Vẫn còn sinh viên ở nhóm 'Cần xác nhận'; vui lòng phân loại trước khi xác nhận")
        # Never trust client-supplied email, name or confirmedBy.
        student = students[sid]
        canonical.append({"studentId": sid, "status": status, "fullName": student.get("fullName", sid),
            "email": student.get("email", ""), "confirmedBy": teacher_id,
            "similarity": scores.get(sid, 0)})
    if seen != set(students):
        raise RequestError("Phải xác nhận đủ danh sách lớp; hãy tải lại kết quả")
    digest = hashlib.sha256(json.dumps(sorted((r["studentId"], r["status"]) for r in canonical)).encode()).hexdigest()
    if session.get("status") == "confirmed":
        if session.get("confirmDigest") != digest:
            raise RequestError("Buổi học đã khóa với nội dung khác", 409)
        return confirmation_result(session_id, db.get_session_attendance(session_id))
    if not db.claim_confirmation(class_id, session_id, digest):
        raise RequestError("Buổi học đang được xác nhận; thử lại cùng nội dung sau 120 giây nếu lần trước bị ngắt", 409)
    before = {r["studentId"]: r["status"] for group in ("present", "uncertain", "absent") for r in scanned.get(group, [])}
    changes = [{"studentId": record["studentId"], "from": before.get(record["studentId"], "unknown"),
                "to": record["status"]} for record in canonical if before.get(record["studentId"]) != record["status"]]
    db.record_confirmation_audit(class_id, session_id, digest, teacher_id, sorted(required_flags), changes)
    existing = {r["studentId"]: r for r in db.get_session_attendance(session_id)}
    db.save_attendance_batch(session_id, canonical)
    # Confirmation is durable even if SSM/SMTP fails or Lambda runs out of time.
    db.mark_session_confirmed(class_id, session_id)
    rows = [existing.get(r["studentId"], {**r, "emailStatus": "pending" if r["status"] == "absent" else "none"}) for r in canonical]
    pending = [r for r in rows if r.get("status") == "absent" and r.get("emailStatus") in ("pending", "failed", "processing")]
    if not pending:
        return confirmation_result(session_id, rows)
    try:
        require_time(context, 18000)
    except RequestError:
        return confirmation_result(session_id, rows)
    user, password = mailer.get_gmail_credentials()
    server = mailer.create_smtp_connection(user, password) if user and password else None
    try:
        for record in pending:
            try:
                require_time(context, 12000)
            except RequestError:
                break
            sid = record["studentId"]
            if not db.acquire_student_email_lock(session_id, sid):
                continue
            status, message, sent_at = "failed", "Không thể kết nối và xác thực với smtp.gmail.com", None
            if server:
                try:
                    ok, message = mailer.send_absence_warning(student_email=record.get("email", ""),
                        student_name=record.get("fullName", sid), student_id=sid,
                        class_name=class_info.get("name", "Lớp học"), session_time=session_time_label(session.get("startedAt", "")), server=server)
                    if ok:
                        status, sent_at = "sent", datetime.now(timezone.utc).isoformat()
                except mailer.DeliveryUncertain:
                    status, message = "delivery_unknown", "SMTP bị ngắt; cần kiểm tra hộp thư trước khi gửi lại"
                    # The connection is no longer safe to reuse.
                    try:
                        server.close()
                    finally:
                        server = None
            db.update_attendance_email_status(session_id, sid, status, message, sent_at)
            record.update(emailStatus=status, emailError=message, emailSentAt=sent_at)
    finally:
        if server:
            try:
                server.quit()
            except Exception:
                server.close()
    return confirmation_result(session_id, rows)
