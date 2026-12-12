"""DynamoDB repository layer for Classes, Students, Sessions, and Attendance."""
import os
import boto3
from botocore.config import Config
from decimal import Decimal
import json
import time
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional, Any

dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"),
    config=Config(connect_timeout=2, read_timeout=3, retries={"total_max_attempts": 1}))

CLASSES_TABLE_NAME = os.environ.get("CLASSES_TABLE", "facepass-classes-prod")
STUDENTS_TABLE_NAME = os.environ.get("STUDENTS_TABLE", "facepass-students-prod")
SESSIONS_TABLE_NAME = os.environ.get("SESSIONS_TABLE", "facepass-sessions-prod")
ATTENDANCE_TABLE_NAME = os.environ.get("ATTENDANCE_TABLE", "facepass-attendance-prod")

classes_tbl = dynamodb.Table(CLASSES_TABLE_NAME)
students_tbl = dynamodb.Table(STUDENTS_TABLE_NAME)
sessions_tbl = dynamodb.Table(SESSIONS_TABLE_NAME)
attendance_tbl = dynamodb.Table(ATTENDANCE_TABLE_NAME)


def _all_items(table, operation, **kwargs):
    items = []
    while True:
        response = getattr(table, operation)(**kwargs)
        items.extend(response.get("Items", []))
        if not response.get("LastEvaluatedKey"):
            return items
        kwargs["ExclusiveStartKey"] = response["LastEvaluatedKey"]


def _conditional_update(table, **kwargs):
    try:
        table.update_item(**kwargs)
        return True
    except Exception as exc:
        if getattr(exc, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        raise

# -----------------------------------------------------------------------------
# Classes Repository
# -----------------------------------------------------------------------------
def get_classes_by_teacher(teacher_id: str) -> List[Dict[str, Any]]:
    # Scan with filter on teacherId (small dataset per school)
    return _all_items(classes_tbl, "scan",
        FilterExpression="teacherId = :t",
        ExpressionAttributeValues={":t": teacher_id}
    )

def get_class(class_id: str) -> Optional[Dict[str, Any]]:
    res = classes_tbl.get_item(Key={"classId": class_id})
    return res.get("Item")

def create_class(class_id: str, name: str, teacher_id: str, collection_id: str) -> Dict[str, Any]:
    item = {
        "classId": class_id,
        "name": name,
        "teacherId": teacher_id,
        "collectionId": collection_id,
        "createdAt": datetime.now(timezone.utc).isoformat()
    }
    classes_tbl.put_item(
        Item=item,
        ConditionExpression="attribute_not_exists(classId)"
    )
    return item

def delete_class(class_id: str):
    """Deletes class record from DynamoDB with conditional existence check."""
    classes_tbl.delete_item(
        Key={"classId": class_id},
        ConditionExpression="attribute_exists(classId)"
    )

# -----------------------------------------------------------------------------
# Students Repository
# -----------------------------------------------------------------------------
def get_students_by_class(class_id: str) -> List[Dict[str, Any]]:
    return _all_items(students_tbl, "query", ConsistentRead=True,
        KeyConditionExpression="classId = :c",
        ExpressionAttributeValues={":c": class_id}
    )

def get_student(class_id: str, student_id: str) -> Optional[Dict[str, Any]]:
    res = students_tbl.get_item(Key={"classId": class_id, "studentId": student_id}, ConsistentRead=True)
    return res.get("Item")

def save_student(class_id: str, student_id: str, full_name: str, email: str, consent_at: Optional[str] = None) -> Dict[str, Any]:
    item = {
        "classId": class_id,
        "studentId": student_id,
        "fullName": full_name,
        "email": email,
        "faceIds": [],
        "consentAt": None,
        "updatedAt": datetime.now(timezone.utc).isoformat()
    }
    # Roster import is not biometric consent and must never erase an existing enrollment.
    students_tbl.put_item(Item=item, ConditionExpression="attribute_not_exists(studentId)")
    return item

def update_student_face_ids(class_id: str, student_id: str, face_ids: List[str]):
    students_tbl.update_item(
        Key={"classId": class_id, "studentId": student_id},
        UpdateExpression="SET faceIds = :f, updatedAt = :u",
        ExpressionAttributeValues={
            ":f": face_ids,
            ":u": datetime.now(timezone.utc).isoformat()
        }
    )

def delete_student(class_id: str, student_id: str):
    students_tbl.delete_item(Key={"classId": class_id, "studentId": student_id})

# -----------------------------------------------------------------------------
# Sessions & Attendance Repository
# -----------------------------------------------------------------------------
def save_session(class_id: str, session_id: str, status: str = "draft") -> Dict[str, Any]:
    item = {
        "classId": class_id,
        "sessionId": session_id,
        "startedAt": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "emailsSentAt": None
    }
    sessions_tbl.put_item(Item=item)
    return item

def get_session(class_id: str, session_id: str) -> Optional[Dict[str, Any]]:
    res = sessions_tbl.get_item(Key={"classId": class_id, "sessionId": session_id}, ConsistentRead=True)
    item = res.get("Item")
    return item if item and ("expiresAt" not in item or item["expiresAt"] > int(time.time())) else None

def mark_session_confirmed(class_id: str, session_id: str, emails_sent_at: Optional[str] = None):
    sessions_tbl.update_item(
        Key={"classId": class_id, "sessionId": session_id},
        UpdateExpression="SET #st = :s, confirmedAt = if_not_exists(confirmedAt, :now), emailsSentAt = :e",
        ConditionExpression="attribute_exists(sessionId) AND #st = :busy",
        ExpressionAttributeNames={"#st": "status"},
        ExpressionAttributeValues={
            ":s": "confirmed",
            ":busy": "confirming",
            ":e": emails_sent_at,
            ":now": datetime.now(timezone.utc).isoformat()
        }
    )

def save_attendance_batch(session_id: str, records: List[Dict[str, Any]]):
    initialize_attendance(session_id, records)


def update_attendance_email_status(
    session_id: str,
    student_id: str,
    status: str,
    error_reason: Optional[str] = None,
    sent_at: Optional[str] = None
):
    expr = "SET emailStatus = :es, emailError = :ee, emailSentAt = :esa, updatedAt = :u"
    vals = {
        ":es": status,
        ":ee": error_reason or "",
        ":esa": sent_at or "",
        ":u": datetime.now(timezone.utc).isoformat()
    }
    attendance_tbl.update_item(
        Key={"sessionId": session_id, "studentId": student_id},
        UpdateExpression=expr,
        ExpressionAttributeValues=vals
    )

def acquire_student_email_lock(session_id: str, student_id: str, timeout_seconds: int = 120) -> bool:
    """
    Atomically acquires email dispatch lock for a student using DynamoDB ConditionExpression.
    Guarantees that only ONE concurrent request can claim the right to dispatch an email.
    If a previous execution died leaving emailStatus='processing', allows reclaiming the lock
    if lockedAt is older than timeout_seconds (default: 120s).
    """
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    cutoff_iso = (now - timedelta(seconds=timeout_seconds)).isoformat()
    try:
        attendance_tbl.update_item(
            Key={"sessionId": session_id, "studentId": student_id},
            UpdateExpression="SET emailStatus = :proc, lockedAt = :now, updatedAt = :now",
            ConditionExpression=(
                "attribute_not_exists(emailStatus) "
                "OR emailStatus = :pending "
                "OR emailStatus = :failed "
                "OR (emailStatus = :proc AND (attribute_not_exists(lockedAt) OR lockedAt < :cutoff))"
            ),
            ExpressionAttributeValues={
                ":proc": "processing",
                ":pending": "pending",
                ":failed": "failed",
                ":cutoff": cutoff_iso,
                ":now": now_iso
            }
        )
        return True
    except Exception as e:
        if hasattr(e, "response") and e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        if "ConditionalCheckFailedException" in str(e):
            return False
        raise

def get_session_attendance(session_id: str) -> List[Dict[str, Any]]:
    return _all_items(attendance_tbl, "query", ConsistentRead=True,
        KeyConditionExpression="sessionId = :s",
        ExpressionAttributeValues={":s": session_id}
    )

def get_sessions_by_class(class_id: str) -> List[Dict[str, Any]]:
    items = _all_items(sessions_tbl, "query", ConsistentRead=True,
        KeyConditionExpression="classId = :c",
        ExpressionAttributeValues={":c": class_id}
    )
    return [item for item in items if "expiresAt" not in item or item["expiresAt"] > int(time.time())]


def begin_enrollment(class_id, student_id, operation_id, consent):
    try:
        result = students_tbl.update_item(
        Key={"classId": class_id, "studentId": student_id},
        UpdateExpression="SET enrollmentOperation = :op, enrollmentState = :busy, pendingFaceIds = :empty, "
                         "enrollmentConsent = :consent REMOVE enrollmentResult",
        ConditionExpression="attribute_exists(studentId) AND attribute_not_exists(dataState) AND "
                            "(attribute_not_exists(enrollmentState) OR enrollmentState = :ready) AND "
                            "(attribute_not_exists(enrollmentOperation) OR enrollmentOperation <> :op)",
        ExpressionAttributeValues={":op": operation_id, ":busy": "processing", ":ready": "ready", ":empty": [], ":consent": consent},
        ReturnValues="ALL_NEW")
        return result["Attributes"]
    except Exception as exc:
        if getattr(exc, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        raise


def checkpoint_enrollment(class_id, student_id, operation_id, face_ids):
    students_tbl.update_item(Key={"classId": class_id, "studentId": student_id},
        UpdateExpression="SET pendingFaceIds = :ids",
        ConditionExpression="enrollmentOperation = :op AND enrollmentState = :busy",
        ExpressionAttributeValues={":ids": face_ids, ":op": operation_id, ":busy": "processing"})


def finish_enrollment(class_id, student_id, operation_id, face_ids, consent, result):
    students_tbl.update_item(Key={"classId": class_id, "studentId": student_id},
        UpdateExpression="SET faceIds = :ids, consentAt = :at, consentClientAt = :client, "
                         "consentVersion = :v, consentRecordedBy = :by, enrollmentState = :ready, "
                         "enrollmentResult = :result, updatedAt = :at REMOVE pendingFaceIds, enrollmentConsent",
        ConditionExpression="enrollmentOperation = :op AND enrollmentState = :busy",
        ExpressionAttributeValues={":ids": face_ids, ":at": consent["consentAt"],
            ":client": consent["consentClientAt"], ":v": consent["consentVersion"],
            ":by": consent["consentRecordedBy"], ":ready": "ready", ":busy": "processing",
            ":op": operation_id, ":result": result})


def fail_enrollment(class_id, student_id, operation_id, reconcile):
    students_tbl.update_item(Key={"classId": class_id, "studentId": student_id},
        UpdateExpression="SET enrollmentState = :state" + ("" if reconcile else " REMOVE enrollmentConsent"),
        ConditionExpression="enrollmentOperation = :op",
        ExpressionAttributeValues={":state": "reconcile" if reconcile else "ready", ":op": operation_id})


def claim_student_deletion(class_id, student_id):
    now = datetime.now(timezone.utc)
    try:
        result = students_tbl.update_item(Key={"classId": class_id, "studentId": student_id},
        UpdateExpression="SET dataState = :deleting, deleteLockedAt = :now",
        ConditionExpression="attribute_exists(studentId) AND "
                            "(attribute_not_exists(enrollmentState) OR enrollmentState = :ready) AND "
                            "(attribute_not_exists(dataState) OR "
                            "(dataState = :deleting AND deleteLockedAt < :cutoff))",
        ExpressionAttributeValues={":deleting": "deleting", ":ready": "ready", ":now": now.isoformat(),
            ":cutoff": (now - timedelta(seconds=120)).isoformat()}, ReturnValues="ALL_NEW")
        return result["Attributes"]
    except Exception as exc:
        if getattr(exc, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        raise


def revoke_student_biometrics(class_id, student_id):
    students_tbl.update_item(Key={"classId": class_id, "studentId": student_id},
        UpdateExpression="SET faceIds = :empty, consentAt = :none, consentWithdrawnAt = :now "
                         "REMOVE dataState, deleteLockedAt, enrollmentState, enrollmentOperation, enrollmentResult, "
                         "pendingFaceIds, enrollmentConsent, consentClientAt, consentVersion, consentRecordedBy",
        ConditionExpression="dataState = :deleting",
        ExpressionAttributeValues={":empty": [], ":none": None, ":now": datetime.now(timezone.utc).isoformat(), ":deleting": "deleting"})


def queue_scan(class_id, session_id, manifest, teacher_id):
    try:
        sessions_tbl.put_item(Item={"classId": class_id, "sessionId": session_id,
            "status": "queued", "manifest": manifest, "teacherId": teacher_id,
            "startedAt": datetime.now(timezone.utc).isoformat(),
            "expiresAt": int(time.time()) + int(os.environ.get("TEMP_SESSION_RETENTION_DAYS", "1")) * 86400},
            ConditionExpression="attribute_not_exists(sessionId)")
        return True
    except Exception as exc:
        if getattr(exc, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        raise


def claim_scan(class_id, session_id, manifest):
    try:
        sessions_tbl.put_item(Item={"classId": class_id, "sessionId": session_id,
            "status": "scanning", "manifest": manifest, "startedAt": datetime.now(timezone.utc).isoformat(),
            "expiresAt": int(time.time()) + int(os.environ.get("TEMP_SESSION_RETENTION_DAYS", "1")) * 86400},
            ConditionExpression="attribute_not_exists(sessionId) OR (#s = :queued AND manifest = :manifest AND expiresAt > :now)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":queued": "queued", ":manifest": manifest, ":now": int(time.time())})
        return True
    except Exception as exc:
        if getattr(exc, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        raise


def finish_scan(class_id, session_id, result):
    # DynamoDB rejects Python float. Bound the cached response before calling this helper.
    stored = json.loads(json.dumps(result), parse_float=Decimal)
    sessions_tbl.update_item(Key={"classId": class_id, "sessionId": session_id},
        UpdateExpression="SET #s = :draft, scanResult = :result",
        ConditionExpression="#s = :scanning",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":draft": "draft", ":scanning": "scanning", ":result": stored})


def fail_scan(class_id, session_id):
    sessions_tbl.update_item(Key={"classId": class_id, "sessionId": session_id},
        UpdateExpression="SET #s = :failed", ConditionExpression="#s = :scanning",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":failed": "scan_failed", ":scanning": "scanning"})


def claim_confirmation(class_id, session_id, digest):
    # Freeze the decision before writing any attendance rows. A crashed attempt may
    # resume the same payload after its short lease, but may never change decisions.
    now = datetime.now(timezone.utc)
    return _conditional_update(sessions_tbl, Key={"classId": class_id, "sessionId": session_id},
        UpdateExpression="SET #s = :busy, confirmDigest = :digest, confirmLockedAt = :now REMOVE expiresAt",
        ConditionExpression="attribute_exists(sessionId) AND (attribute_not_exists(expiresAt) OR expiresAt > :epoch) AND (#s = :draft OR "
                            "(#s = :busy AND confirmDigest = :digest AND confirmLockedAt < :cutoff))",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":draft": "draft", ":busy": "confirming", ":digest": digest,
            ":now": now.isoformat(), ":epoch": int(time.time()), ":cutoff": (now - timedelta(seconds=120)).isoformat()})


def initialize_attendance(session_id, records):
    # Do not reset sent/processing checkpoints on retries or concurrent requests.
    for record in records:
        item = {key: record.get(key) for key in ("studentId", "fullName", "email", "status", "confirmedBy")}
        item.update(sessionId=session_id, similarity=str(record.get("similarity", 0)),
            emailStatus="pending" if record["status"] == "absent" else "none",
            updatedAt=datetime.now(timezone.utc).isoformat())
        try:
            attendance_tbl.put_item(Item=item, ConditionExpression="attribute_not_exists(studentId)")
        except Exception as exc:
            if getattr(exc, "response", {}).get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise


def record_confirmation_audit(class_id, session_id, digest, actor, reviewed, changes):
    sessions_tbl.update_item(Key={"classId": class_id, "sessionId": session_id},
        UpdateExpression="SET confirmationAudit = if_not_exists(confirmationAudit, :audit)",
        ConditionExpression="confirmDigest = :digest AND #s = :busy",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":digest": digest, ":busy": "confirming", ":audit": {
            "actor": actor, "confirmedAt": datetime.now(timezone.utc).isoformat(),
            "reviewedFlags": reviewed, "changes": changes, "digest": digest}})


