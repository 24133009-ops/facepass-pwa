"""One UTF-8 SES message per absent student. Never log addresses or message bodies."""
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from common.log_utils import log_error
from common.validators import is_valid_email

REGION = os.getenv("AWS_REGION", "ap-southeast-1")
SENDER = os.getenv("SES_SENDER_EMAIL", "")
QUEUE_URL = os.getenv("ABSENCE_QUEUE_URL")
# Avoid SDK retries of ambiguous SendEmail timeouts (no SES idempotency token).
ses = boto3.client("ses", region_name=REGION, config=Config(
    connect_timeout=2, read_timeout=4, retries={"total_max_attempts": 1}))
sqs = boto3.client("sqs", region_name=REGION) if QUEUE_URL else None


def session_label(session):
    raw = session.get("startedAt")
    if not raw:
        return "Theo lịch sử điểm danh trên FacePass"
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if not moment.tzinfo:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone(timedelta(hours=7))).strftime("%H:%M ngày %d/%m/%Y")
    except ValueError:
        return "Theo lịch sử điểm danh trên FacePass"


def single_line(text):
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(text)).strip()


EMAIL_TEMPLATE = (
    "Chào {student_name} (MSSV {student_id}),\n\n"
    "Bạn được ghi nhận VẮNG MẶT trong buổi học {class_name} lúc {session_time}.\n"
    "Nếu có nhầm lẫn, vui lòng liên hệ trực tiếp với Giảng viên phụ trách lớp "
    "để kiểm tra lại kết quả điểm danh.\n\nTrân trọng,\nFacePass"
)


def send_absence_warning(student_email, student_name, student_id, class_name, session_time):
    if not is_valid_email(student_email):
        return False, "Email sinh viên không hợp lệ"
    if not is_valid_email(SENDER):
        return False, "Chưa cấu hình địa chỉ gửi Amazon SES"
    course = single_line(class_name)
    subject = f"[FacePass] Thông báo vắng học môn {course}"
    body = EMAIL_TEMPLATE.format(student_name=single_line(student_name), student_id=single_line(student_id),
                                 class_name=course, session_time=single_line(session_time))
    for attempt in range(3):
        try:
            result = ses.send_email(
                Source=SENDER,
                Destination={"ToAddresses": [student_email]},
                Message={"Subject": {"Data": subject, "Charset": "UTF-8"},
                         "Body": {"Text": {"Data": body, "Charset": "UTF-8"}}},
            )
            if not result.get("MessageId"):
                return False, "SES chưa xác nhận tiếp nhận thư"
            print(json.dumps({"event": "SES_ACCEPTED", "messageId": result["MessageId"]}))
            return True, None
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in ("Throttling", "TooManyRequestsException") and attempt < 2:
                time.sleep(1.1 * (attempt + 1))
                continue
            log_error("SES_REJECTED", exc)
            if code == "MessageRejected":
                return False, "SES từ chối thư. Kiểm tra địa chỉ đã xác minh và giới hạn sandbox."
            return False, "SES chưa nhận thư. Kiểm tra quyền gửi và hạn mức."
        except Exception as exc:
            log_error("SES_SEND_ERROR", exc)
            return False, "Không xác định được kết quả gửi. Kiểm tra trước khi gửi lại."


def enqueue(class_id, session_id, student_id):
    # A single FIFO group serializes sandbox sends across all large classes.
    sqs.send_message(QueueUrl=QUEUE_URL, MessageGroupId="attendance",
                     MessageBody=json.dumps([class_id, session_id, student_id]))


def process_queue(event, context):
    from common import dynamodb as db
    for message in event["Records"]:
        class_id, session_id, student_id = json.loads(message["body"])
        session = db.get_session(class_id, session_id)
        if not session:
            continue
        record = db.attendance_tbl.get_item(
            Key={"sessionId": session_id, "studentId": student_id}, ConsistentRead=True
        ).get("Item")
        if not record or record.get("status") != "absent" or record.get("emailStatus") != "pending":
            continue
        student = db.get_student(class_id, student_id)
        course = db.get_class(class_id)
        if not db.acquire_student_email_lock(session_id, student_id):
            continue
        if not course or not student or student.get("email") != record.get("email"):
            ok, reason = False, "Danh sách lớp hoặc email sinh viên đã thay đổi."
        else:
            ok, reason = send_absence_warning(record.get("email"), student.get("fullName", student_id),
                                              student_id, course["name"], session_label(session))
        db.update_attendance_email_status(session_id, student_id, "sent" if ok else "failed",
                                          reason, datetime.now().isoformat() if ok else None)
        time.sleep(1.05)
