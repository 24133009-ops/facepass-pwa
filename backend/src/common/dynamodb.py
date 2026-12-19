"""DynamoDB repository layer for Classes, Students, Sessions, and Attendance."""
import os
import time
import boto3
from botocore.exceptions import ClientError
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Any

dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"))

CLASSES_TABLE_NAME = os.environ.get("CLASSES_TABLE", "facepass-classes-prod")
STUDENTS_TABLE_NAME = os.environ.get("STUDENTS_TABLE", "facepass-students-prod")
SESSIONS_TABLE_NAME = os.environ.get("SESSIONS_TABLE", "facepass-sessions-prod")
ATTENDANCE_TABLE_NAME = os.environ.get("ATTENDANCE_TABLE", "facepass-attendance-prod")

classes_tbl = dynamodb.Table(CLASSES_TABLE_NAME)
students_tbl = dynamodb.Table(STUDENTS_TABLE_NAME)
sessions_tbl = dynamodb.Table(SESSIONS_TABLE_NAME)
attendance_tbl = dynamodb.Table(ATTENDANCE_TABLE_NAME)

# -----------------------------------------------------------------------------
# Classes Repository
# -----------------------------------------------------------------------------
def get_classes_by_teacher(teacher_id: str) -> List[Dict[str, Any]]:
    # Scan with filter on teacherId (small dataset per school)
    response = classes_tbl.scan(
        FilterExpression="teacherId = :t",
        ExpressionAttributeValues={":t": teacher_id}
    )
    return response.get("Items", [])

def get_class(class_id: str) -> Optional[Dict[str, Any]]:
    res = classes_tbl.get_item(Key={"classId": class_id})
    return res.get("Item")

def create_class(class_id: str, name: str, teacher_id: str, collection_id: str) -> Dict[str, Any]:
    item = {
        "classId": class_id,
        "name": name,
        "teacherId": teacher_id,
        "collectionId": collection_id,
        "createdAt": datetime.now().isoformat()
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
    res = students_tbl.query(
        KeyConditionExpression="classId = :c",
        ExpressionAttributeValues={":c": class_id}
    )
    return res.get("Items", [])

def get_student(class_id: str, student_id: str) -> Optional[Dict[str, Any]]:
    res = students_tbl.get_item(Key={"classId": class_id, "studentId": student_id})
    return res.get("Item")

def save_student(class_id: str, student_id: str, full_name: str, email: str, consent_at: Optional[str] = None) -> Dict[str, Any]:
    item = {
        "classId": class_id,
        "studentId": student_id,
        "fullName": full_name,
        "email": email,
        "faceIds": [],
        "consentAt": consent_at or datetime.now().isoformat(),
        "updatedAt": datetime.now().isoformat()
    }
    students_tbl.put_item(Item=item)
    return item

def add_student_face(class_id: str, student_id: str, face_id: str, consent_at: str) -> List[str]:
    """Append once without overwriting another enrollment or recreating a deleted student."""
    key = {"classId": class_id, "studentId": student_id}
    try:
        response = students_tbl.update_item(
            Key=key,
            UpdateExpression="SET faceIds = list_append(if_not_exists(faceIds, :empty), :one), "
                             "consentAt = :consent, updatedAt = :now",
            ConditionExpression="attribute_exists(studentId) AND "
                                "(attribute_not_exists(faceIds) OR NOT contains(faceIds, :id))",
            ExpressionAttributeValues={":empty": [], ":one": [face_id], ":id": face_id,
                                       ":consent": consent_at, ":now": datetime.now().isoformat()},
            ReturnValues="ALL_NEW",
        )
        return response["Attributes"]["faceIds"]
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        current = students_tbl.get_item(Key=key, ConsistentRead=True).get("Item", {})
        if face_id not in current.get("faceIds", []):
            raise
        return current["faceIds"]

def delete_student(class_id: str, student_id: str):
    students_tbl.delete_item(Key={"classId": class_id, "studentId": student_id})

# -----------------------------------------------------------------------------
# Sessions & Attendance Repository
# -----------------------------------------------------------------------------
def open_scan(class_id, session_id, teacher_id, photo_key):
    sessions_tbl.put_item(Item={
        "classId": class_id, "sessionId": session_id, "teacherId": teacher_id,
        "photoKey": photo_key, "status": "pending", "startedAt": datetime.now().isoformat(),
        "scanExpires": int(time.time()) + 86400,
    }, ConditionExpression="attribute_not_exists(sessionId)")


def claim_scan(class_id, session_id, photo_key, request_id, lease_seconds):
    now = int(time.time())
    try:
        response = sessions_tbl.update_item(
            Key={"classId": class_id, "sessionId": session_id},
            ConditionExpression="photoKey = :key AND (#st = :pending OR (#st = :busy AND leaseUntil <= :now))",
            UpdateExpression="SET #st = :busy, leaseUntil = :lease, scanOwner = :owner ADD scanAttempts :one",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":key": photo_key, ":pending": "pending", ":busy": "processing",
                                       ":now": now, ":lease": now + lease_seconds, ":owner": request_id, ":one": 1},
            ReturnValues="ALL_NEW",
        )
        return response["Attributes"]
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return None


def finish_scan(class_id, session_id, request_id, status, result_key=None):
    values = {":st": status, ":owner": request_id}
    update = "SET #st = :st"
    remove = " REMOVE scanOwner, leaseUntil"
    if result_key:
        update += ", resultKey = :result"
        values[":result"] = result_key
        remove += ", scanExpires"
    sessions_tbl.update_item(
        Key={"classId": class_id, "sessionId": session_id},
        ConditionExpression="scanOwner = :owner",
        UpdateExpression=update + remove,
        ExpressionAttributeNames={"#st": "status"}, ExpressionAttributeValues=values,
    )


def save_session(class_id: str, session_id: str, status: str = "draft") -> Dict[str, Any]:
    item = {
        "classId": class_id,
        "sessionId": session_id,
        "startedAt": datetime.now().isoformat(),
        "status": status,
        "emailsSentAt": None
    }
    sessions_tbl.put_item(Item=item)
    return item

def get_session(class_id: str, session_id: str) -> Optional[Dict[str, Any]]:
    res = sessions_tbl.get_item(Key={"classId": class_id, "sessionId": session_id}, ConsistentRead=True)
    return res.get("Item")

def mark_session_confirmed(class_id: str, session_id: str, emails_sent_at: Optional[str] = None):
    sessions_tbl.update_item(
        Key={"classId": class_id, "sessionId": session_id},
        UpdateExpression="SET #st = :s, emailsSentAt = :e",
        ExpressionAttributeNames={"#st": "status"},
        ExpressionAttributeValues={
            ":s": "confirmed",
            ":e": emails_sent_at or datetime.now().isoformat()
        }
    )

def claim_confirmation(class_id: str, session_id: str) -> bool:
    # Do not let a concurrent batch overwrite the first request's per-student locks.
    now = int(time.time())
    try:
        sessions_tbl.update_item(
            Key={"classId": class_id, "sessionId": session_id},
            UpdateExpression="SET confirmingUntil = :until",
            ConditionExpression="attribute_exists(classId) AND #st <> :confirmed AND "
                                "(attribute_not_exists(confirmingUntil) OR confirmingUntil < :now)",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":confirmed": "confirmed", ":until": now + 60, ":now": now},
        )
        return True
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def save_attendance_batch(session_id: str, records: List[Dict[str, Any]]):
    with attendance_tbl.batch_writer() as batch:
        for r in records:
            batch.put_item(Item={
                "sessionId": session_id,
                "studentId": r["studentId"],
                "fullName": r.get("fullName", ""),
                "email": r.get("email", ""),
                "status": r.get("status", "absent"),
                "similarity": str(r.get("similarity", 0)),
                "confirmedBy": r.get("confirmedBy", "system"),
                "emailStatus": r.get("emailStatus", "none" if r.get("status") == "present" else "pending"),
                "emailError": r.get("emailError", ""),
                "emailSentAt": r.get("emailSentAt", ""),
                "updatedAt": datetime.now().isoformat()
            })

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
        ":u": datetime.now().isoformat()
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
    now = datetime.now()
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
    res = attendance_tbl.query(
        KeyConditionExpression="sessionId = :s",
        ExpressionAttributeValues={":s": session_id}
    )
    return res.get("Items", [])

def get_sessions_by_class(class_id: str) -> List[Dict[str, Any]]:
    res = sessions_tbl.query(
        KeyConditionExpression="classId = :c",
        ExpressionAttributeValues={":c": class_id}
    )
    return res.get("Items", [])


