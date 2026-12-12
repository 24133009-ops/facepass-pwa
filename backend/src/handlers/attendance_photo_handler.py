"""Run complete 1..4-photo manifests via S3, using the same safe scan service as HTTP."""
import hashlib
import json
import os
from urllib.parse import unquote_plus

import boto3
from botocore.config import Config
from common import attendance as service, dynamodb as db
from common.operations import identifier, image_keys, RequestError, purge_photos
from common.log_utils import log_error

PHOTO_BUCKET = os.environ.get("PHOTO_BUCKET", "")
s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"),
    config=Config(connect_timeout=2, read_timeout=4, retries={"total_max_attempts": 1}))


def process_record(record, context):
    if record.get("eventSource") != "aws:s3" or not record.get("eventName", "").startswith("ObjectCreated:"):
        return
    source = record.get("s3", {})
    key = unquote_plus(source.get("object", {}).get("key", ""))
    parts = key.split("/")
    if (source.get("bucket", {}).get("name") != PHOTO_BUCKET or len(parts) != 4
            or parts[0] != "scan-jobs" or not parts[3].endswith(".json")):
        return
    teacher_prefix, class_id = parts[1], identifier(parts[2])
    upload_id = identifier(parts[3][:-5])
    session_id = service.scoped_session_id(class_id, upload_id)
    session = db.get_session(class_id, session_id)
    if not session or session.get("status") != "queued":
        return  # Duplicate/out-of-order S3 deliveries must not rerun a completed or failed scan.
    teacher_id = session.get("teacherId", "")
    expected_teacher = "".join(c if c.isalnum() or c in "-_." else "_" for c in teacher_id)
    class_info = db.get_class(class_id)
    if not teacher_id or teacher_prefix != expected_teacher or not class_info or class_info.get("teacherId") != teacher_id:
        return
    etag = source.get("object", {}).get("eTag", "").strip('"')
    photo_manifest = s3.get_object(Bucket=PHOTO_BUCKET, Key=key, IfMatch=f'"{etag}"')
    payload = photo_manifest["Body"].read(8193)
    if len(payload) > 8192:
        raise RequestError("Job manifest exceeds the size limit")
    body = json.loads(payload)
    if body.get("teacherId") != teacher_id or body.get("classId") != class_id or body.get("sessionId") != upload_id:
        raise RequestError("Job manifest does not match its session")
    prefix = f"attendance/{expected_teacher}/{class_id}/"
    keys = image_keys(body, prefix, upload_id, 4, legacy_key=f"{prefix}{upload_id}.jpg")
    if hashlib.sha256(json.dumps(sorted(keys)).encode()).hexdigest() != session.get("manifest"):
        raise RequestError("Job manifest does not match its authorized photo set")
    try:
        service.scan(body, class_id, class_info, prefix, s3, PHOTO_BUCKET, context)
    except RequestError as exc:
        if exc.status != 409:
            log_error("ASYNC_SCAN_REJECTED", exc, context)
    except Exception as exc:
        # scan() persists scan_failed before raising. Result API exposes failure, never absence.
        log_error("ASYNC_SCAN_ERROR", exc, context)
    finally:
        purge_photos(s3, PHOTO_BUCKET, [key], log_error, context)


def lambda_handler(event, context):
    for record in event.get("Records", []):
        try:
            process_record(record, context)
        except Exception as exc:
            log_error("ASYNC_SCAN_RETRY", exc, context)
            # Preserve Lambda retries without exposing AWS messages, keys or identities in the traceback.
            raise RuntimeError("Asynchronous scan infrastructure unavailable") from None
