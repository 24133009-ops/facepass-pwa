"""Process group-photo uploads delivered by S3, independently of the browser."""
import json
import os
from datetime import datetime
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import ClientError
from common import dynamodb as db
from common import rekognition as rek

PHOTO_BUCKET = os.environ.get("PHOTO_BUCKET", "")
REVIEW_THRESHOLD = float(os.environ.get("FACE_REVIEW_THRESHOLD", "80"))
PRESENT_THRESHOLD = float(os.environ.get("FACE_PRESENT_THRESHOLD", "90"))
if not 0 <= REVIEW_THRESHOLD < PRESENT_THRESHOLD <= 100:
    raise ValueError("Expected 0 <= FACE_REVIEW_THRESHOLD < FACE_PRESENT_THRESHOLD <= 100")
s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"))


def scan_photo(group_photo_bytes, class_id, sess_id, class_info):
    collection_id = class_info["collectionId"]
    class_name = class_info["name"]
    # Step 1: Detect all faces and crop with +20% padding using Pillow
    cropped_faces = rek.detect_and_crop_all_faces(group_photo_bytes, padding_ratio=0.20)

    # Step 2: Retrieve all enrolled students in class
    all_students = db.get_students_by_class(class_id)
    student_dict = {st["studentId"]: st for st in all_students}

    # Step 3: Match each cropped face against Rekognition Collection
    detected_matches = {} # studentId -> best match object
    unknown_faces = []

    for face in cropped_faces:
        match = rek.search_face_in_collection(collection_id, face["croppedBytes"], threshold=REVIEW_THRESHOLD)
        registered = student_dict.get(match["studentId"], {}).get("faceIds", []) if match else []
        if match and match["faceId"] in registered:
            st_id = match["studentId"]
            sim = match["similarity"]
            # Deduplicate: if duplicate detection, keep higher similarity
            if st_id not in detected_matches or sim > detected_matches[st_id]["similarity"]:
                detected_matches[st_id] = {
                    "studentId": st_id,
                    "similarity": sim,
                    "boundingBox": face["boundingBox"]
                }
        else:
            unknown_faces.append({
                "boundingBox": face["boundingBox"],
                "confidence": face["confidence"]
            })

    # Step 4: Classify into Present (>=90%), Uncertain (80-90%), and Absent
    present_list = []
    uncertain_list = []
    matched_ids = set()

    for st_id, match_data in detected_matches.items():
        st_info = student_dict.get(st_id, {})
        full_name = st_info.get("fullName", st_id)
        email = st_info.get("email", "")
        sim = match_data["similarity"]
        matched_ids.add(st_id)

        record = {
            "studentId": st_id,
            "fullName": full_name,
            "email": email,
            "similarity": sim,
            "boundingBox": match_data["boundingBox"]
        }

        if sim >= PRESENT_THRESHOLD:
            record["status"] = "present"
            present_list.append(record)
        else:
            record["status"] = "uncertain"
            uncertain_list.append(record)

    # Absent: enrolled students not matched
    absent_list = []
    for st in all_students:
        st_id = st["studentId"]
        if st_id not in matched_ids:
            absent_list.append({
                "studentId": st_id,
                "fullName": st.get("fullName", st_id),
                "email": st.get("email", ""),
                "status": "absent",
                "similarity": 0.0,
                "boundingBox": None
            })

    return {
        "sessionId": sess_id,
        "classId": class_id,
        "className": class_name,
        "scannedAt": datetime.now().isoformat(),
        "summary": {
            "totalEnrolled": len(all_students),
            "presentCount": len(present_list),
            "uncertainCount": len(uncertain_list),
            "absentCount": len(absent_list),
            "unknownCount": len(unknown_faces)
        },
        "present": present_list,
        "uncertain": uncertain_list,
        "absent": absent_list,
        "unknowns": unknown_faces
    }


def process_record(record, context):
    if record.get("eventSource") != "aws:s3" or not record.get("eventName", "").startswith("ObjectCreated:"):
        return
    source = record["s3"]
    key = unquote_plus(source["object"]["key"])
    parts = key.split("/")
    if (source["bucket"]["name"] != PHOTO_BUCKET or len(parts) != 4
            or parts[0] != "attendance" or not parts[3].endswith(".jpg")):
        return
    class_id = parts[2]
    session_id = parts[3][:-4]
    claim = db.claim_scan(class_id, session_id, key, context.aws_request_id,
                          context.get_remaining_time_in_millis() // 1000 + 1)
    if not claim:
        return
    try:
        class_info = db.get_class(class_id)
        if not class_info or class_info["teacherId"] != claim["teacherId"]:
            db.finish_scan(class_id, session_id, context.aws_request_id, "failed")
            return
        etag = source["object"]["eTag"].strip('"')
        photo = s3.get_object(Bucket=PHOTO_BUCKET, Key=key, IfMatch=f'"{etag}"')
        result = scan_photo(photo["Body"].read(), class_id, session_id, class_info)
        result_key = f"scan-results/{class_id}/{session_id}/{context.aws_request_id}.json"
        s3.put_object(Bucket=PHOTO_BUCKET, Key=result_key, ContentType="application/json",
                      Body=json.dumps(result, ensure_ascii=False).encode("utf-8"))
        db.finish_scan(class_id, session_id, context.aws_request_id, "draft", result_key)
    except Exception as exc:
        permanent = isinstance(exc, ClientError) and exc.response["Error"]["Code"] in {
            "InvalidImageFormatException", "ImageTooLargeException", "NoSuchKey", "PreconditionFailed"
        }
        retry = not permanent and claim["scanAttempts"] < 3
        db.finish_scan(class_id, session_id, context.aws_request_id, "pending" if retry else "failed")
        if retry:
            raise
        return


def lambda_handler(event, context):
    for record in event["Records"]:
        process_record(record, context)
