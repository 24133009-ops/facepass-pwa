"""Validation and bounded processing shared by the biometric handlers."""
import re
from datetime import datetime, timezone, timedelta

CONSENT_VERSION = "2026-12-03"
IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class RequestError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise RequestError("Mã thao tác không hợp lệ")
    return value


def image_keys(body, prefix, operation_id, limit, legacy_key=None):
    if "s3Keys" in body and "s3Key" in body:
        raise RequestError("Chỉ được cung cấp một định dạng danh sách ảnh")
    keys = body.get("s3Keys", [body.get("s3Key")])
    if (not isinstance(keys, list) or not 1 <= len(keys) <= limit
            or not all(isinstance(key, str) for key in keys)
            or len(keys) != len(set(keys))):
        raise RequestError("Danh sách ảnh không hợp lệ")
    allowed = {f"{prefix}{operation_id}/{index}.jpg" for index in range(limit)}
    if legacy_key:
        allowed.add(legacy_key)
    if not set(keys).issubset(allowed):
        raise RequestError("Khóa ảnh không thuộc phạm vi sinh viên/buổi học được phân quyền", 403)
    return keys


def validate_consent(body):
    if body.get("consentAgreed") is not True or not body.get("consentAt"):
        raise RequestError("Bắt buộc sinh viên phải đồng ý xử lý sinh trắc học trước khi đăng ký.", 403)
    version = body.get("consentVersion", CONSENT_VERSION)
    if version != CONSENT_VERSION or ("s3Keys" in body and "consentVersion" not in body):
        raise RequestError("Phiên bản cam kết đã thay đổi, vui lòng xác nhận lại", 403)
    try:
        client_time = datetime.fromisoformat(body["consentAt"].replace("Z", "+00:00"))
        if client_time.tzinfo is None:
            raise ValueError("timezone required")
        if client_time > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValueError("future consent")
    except (ValueError, TypeError, AttributeError):
        raise RequestError("Thời điểm đồng ý không hợp lệ") from None
    return {"consentAt": datetime.now(timezone.utc).isoformat(),
            "consentClientAt": body["consentAt"], "consentVersion": version}


def require_time(context, milliseconds=5000):
    if context is not None and context.get_remaining_time_in_millis() < milliseconds:
        raise RequestError("Không đủ thời gian xử lý an toàn; hãy thử lại với ít ảnh/khuôn mặt hơn.", 503)


def purge_photos(s3, bucket, keys, log_error, context):
    purged = True
    for key in keys:
        try:
            s3.delete_object(Bucket=bucket, Key=key)
        except Exception as exc:
            purged = False
            log_error("PHOTO_PURGE_FAILED", exc, context)
    return purged


def session_time_label(value):
    try:
        started = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)  # Legacy Lambda timestamp.
        return started.astimezone(timezone(timedelta(hours=7))).strftime("%H:%M ngày %d/%m/%Y (UTC+7)")
    except (ValueError, AttributeError):
        return "Buổi học đã xác nhận"
