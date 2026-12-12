"""Opt-in AWS auth/ownership/failure-path checks using disposable synthetic data, never real faces or mail."""
import argparse
import io
import json
from pathlib import Path
import re
import secrets
import ssl
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener
import uuid

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.config import Config
from PIL import Image


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward JWTs or presigned fields to another endpoint.


def https_origin(value, region):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or parsed.username or parsed.password or parsed.port
            or parsed.query or parsed.fragment or parsed.path not in ("", "/")
            or not (parsed.hostname or "").endswith(f".execute-api.{region}.amazonaws.com")):
        raise ValueError("Stack API output is not a plain regional HTTPS API Gateway origin")
    return value.rstrip("/")


def exchange(url, method="GET", token=None, body=None, content_type="application/json", timeout=15):
    headers = {"User-Agent": "FacePass-synthetic-AWS-QA/1", "Cache-Control": "no-store"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        headers["Content-Type"] = content_type
    opener = build_opener(NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
    request = Request(url, data=body, headers=headers, method=method)
    try:
        response = opener.open(request, timeout=timeout)
    except HTTPError as exc:
        response = exc
    with response:
        payload = response.read(1_000_001)
        if len(payload) > 1_000_000:
            raise ValueError("Response exceeded the QA limit")
        try:
            data = json.loads(payload) if payload else {}
        except (ValueError, UnicodeError):
            data = {}
        return response.code, data


def multipart(fields, photo):
    boundary = "facepass-qa-" + uuid.uuid4().hex
    pieces = []
    for name, value in fields.items():
        if (not re.fullmatch(r"[A-Za-z0-9_-]+", name) or not isinstance(value, str)
                or len(value) > 16384 or "\r" in value or "\n" in value):
            raise ValueError("Invalid presigned form field")
        pieces.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    pieces.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="synthetic.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode(),
                   photo, f"\r\n--{boundary}--\r\n".encode()])
    return b"".join(pieces), "multipart/form-data; boundary=" + boundary


def all_items(table, operation, **kwargs):
    while True:
        page = getattr(table, operation)(**kwargs)
        yield from page.get("Items", [])
        if not page.get("LastEvaluatedKey"):
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def run(args):
    report = {"scope": "AWS auth/ownership/no-face/failed-confirm checks only; no real face accuracy or email delivery verified.",
              "runId": uuid.uuid4().hex[:16], "checks": [], "cleanup": []}
    clients, tables, users, owners, photo_keys = {}, {}, [], [], set()
    class_name = "SYNTHETIC AWS QA " + report["runId"]
    class_id = session_id = api = bucket = None

    def record(name, passed):
        report["checks"].append({"name": name, "passed": bool(passed)})
        if not passed:
            raise RuntimeError("QA expectation failed")

    def call(path, token=None, method="GET", body=None, timeout=15):
        return exchange(api + "/api" + path, method, token,
                        json.dumps(body).encode() if body is not None else None, timeout=timeout)

    def cleanup_step(name, action):
        try:
            action()
            report["cleanup"].append({"name": name, "passed": True})
            return True
        except Exception:
            report["cleanup"].append({"name": name, "passed": False})
            return False

    try:
        session = boto3.Session(profile_name=args.profile, region_name=args.region)
        config = Config(connect_timeout=3, read_timeout=10, retries={"total_max_attempts": 1})
        for service in ("cloudformation", "cognito-idp", "rekognition", "s3"):
            clients[service] = session.client(service, config=config)
        cfn, cognito = clients["cloudformation"], clients["cognito-idp"]
        stack = cfn.describe_stacks(StackName=args.stack_name)["Stacks"][0]
        outputs = {entry["OutputKey"]: entry["OutputValue"] for entry in stack["Outputs"]}
        api = https_origin(outputs["ApiUrl"], args.region)
        bucket, pool, client_id = outputs["PhotoBucketName"], outputs["UserPoolId"], outputs["UserPoolClientId"]
        database = session.resource("dynamodb", config=config)
        for page in cfn.get_paginator("list_stack_resources").paginate(StackName=args.stack_name):
            for item in page["StackResourceSummaries"]:
                name = item["LogicalResourceId"]
                if name in ("ClassesTable", "StudentsTable", "SessionsTable", "AttendanceTable"):
                    tables[name] = database.Table(item["PhysicalResourceId"])
        if len(tables) != 4:
            raise ValueError("Cannot identify all QA cleanup tables")

        tokens = []
        for suffix in ("a", "b"):
            username = f"facepass-qa-{report['runId']}-{suffix}@example.invalid"
            users.append((pool, username))  # Include ambiguous create timeouts in cleanup.
            password = "Aa1!" + secrets.token_urlsafe(32)
            created = cognito.admin_create_user(UserPoolId=pool, Username=username,
                TemporaryPassword=password, MessageAction="SUPPRESS",
                UserAttributes=[{"Name": "email", "Value": username}])
            attributes = {entry["Name"]: entry["Value"] for entry in created["User"]["Attributes"]}
            # Match common.auth.get_teacher_id: email, then Cognito username, then sub.
            owners.append(attributes.get("email") or created["User"].get("Username") or attributes["sub"])
            auth = cognito.initiate_auth(ClientId=client_id, AuthFlow="USER_PASSWORD_AUTH",
                AuthParameters={"USERNAME": username, "PASSWORD": password})
            record("temporary user " + suffix + " requires password change", auth.get("ChallengeName") == "NEW_PASSWORD_REQUIRED")
            auth = cognito.respond_to_auth_challenge(ClientId=client_id, ChallengeName="NEW_PASSWORD_REQUIRED",
                Session=auth["Session"], ChallengeResponses={"USERNAME": auth.get("ChallengeParameters", {}).get("USER_ID_FOR_SRP", username),
                    "NEW_PASSWORD": "Aa1!" + secrets.token_urlsafe(32)})
            token = auth.get("AuthenticationResult", {}).get("IdToken")
            record("user " + suffix + " completes password change", isinstance(token, str) and bool(token))
            tokens.append(token)
        token_a, token_b = tokens
        record("unauthenticated class listing denied", call("/classes")[0] == 401)
        status, created = call("/classes", token_a, "POST", {"name": class_name})
        record("owner creates synthetic class", status == 201)
        info = created["class"]
        class_id = info["classId"]
        record("created class belongs to QA owner", info.get("teacherId") == owners[0] and info.get("name") == class_name)
        record("owner reads own class", call("/classes/" + class_id, token_a)[0] == 200)
        record("second teacher denied access", call("/classes/" + class_id, token_b)[0] == 403)
        student_id = "QA" + report["runId"]
        status, _ = call(f"/classes/{class_id}/students", token_a, "POST",
            {"studentId": student_id, "fullName": "Synthetic QA Student", "email": "qa@example.invalid"})
        record("synthetic student added without biometric consent", status == 201)
        photo = io.BytesIO()
        Image.new("RGB", (768, 768), "black").save(photo, format="JPEG", quality=90)
        image = photo.getvalue()
        if not 5000 <= len(image) <= 512000:
            raise ValueError("Synthetic JPEG outside QA limits")
        upload_id = str(uuid.uuid4())
        status, upload = call(f"/classes/{class_id}/attendance/upload-url?sessionId={upload_id}&sampleIndex=0", token_a)
        record("presigned upload issued", status == 200)
        safe_owner = "".join(c if c.isalnum() or c in "-_." else "_" for c in owners[0])
        expected_key = f"attendance/{safe_owner}/{class_id}/{upload_id}/0.jpg"
        record("upload key scoped to QA class", upload.get("s3Key") == expected_key)
        post = upload["presignedPost"]
        endpoint = urlsplit(post["url"])
        if (endpoint.scheme != "https" or endpoint.username or endpoint.password or endpoint.port
                or endpoint.query or endpoint.fragment or (endpoint.hostname, endpoint.path.rstrip("/")) not in
                ((f"{bucket}.s3.{args.region}.amazonaws.com", ""), (f"s3.{args.region}.amazonaws.com", "/" + bucket))):
            raise ValueError("Presigned upload target does not match the stack photo bucket")
        if post["fields"].get("key") != expected_key or post["fields"].get("Content-Type") != "image/jpeg":
            raise ValueError("Presigned form does not match its authorized JPEG")
        photo_keys.add(expected_key)
        body, content_type = multipart(post["fields"], image)
        record("synthetic JPEG uploaded", exchange(post["url"], "POST", body=body, content_type=content_type)[0] in (200, 201, 204))
        session_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"facepass:{len(class_id)}:{class_id}:{upload_id}"))
        photo_keys.add(f"scan-jobs/{safe_owner}/{class_id}/{upload_id}.json")
        status, queued = call(f"/classes/{class_id}/attendance/scan", token_a, "POST",
            {"sessionId": upload_id, "s3Keys": [expected_key]})
        record("scan queued with server scoped ID", status == 202 and queued.get("sessionId") == session_id)
        deadline = time.monotonic() + 150
        result = {}
        while time.monotonic() < deadline:
            remaining = max(0.1, min(15, deadline - time.monotonic()))
            status, result = call(f"/classes/{class_id}/attendance/{session_id}/result", token_a, timeout=remaining)
            if status != 202:
                break
            time.sleep(max(0, min(1.5, deadline - time.monotonic())))
        record("no-face image rejected without fabricated absences", status == 422 and "absent" not in result and "present" not in result)
        status, _ = call(f"/classes/{class_id}/attendance/{session_id}/confirm", token_a, "POST",
            {"records": [{"studentId": student_id, "status": "present"}], "reviewedFlags": []})
        record("failed scan cannot be confirmed", status == 409)
    except Exception as exc:
        record_failure = {"name": "flow completed without infrastructure or expectation errors", "passed": False,
                          "errorType": type(exc).__name__}
        report["checks"].append(record_failure)
    finally:
        # Discover only this run's classes, including an ambiguous API create timeout.
        owned = []
        if owners and "ClassesTable" in tables:
            def discover():
                for owner in owners:
                    owned.extend(all_items(tables["ClassesTable"], "scan", ConsistentRead=True,
                        FilterExpression=Attr("teacherId").eq(owner) & Attr("name").eq(class_name)))
            cleanup_step("discover this run's synthetic classes", discover)
        for info in owned:
            cid = info["classId"]

            def remove_class_data():
                sessions = list(all_items(tables["SessionsTable"], "query", ConsistentRead=True,
                    KeyConditionExpression=Key("classId").eq(cid)))
                if any(item.get("status") in ("queued", "scanning") for item in sessions):
                    raise RuntimeError("Do not remove data while the scan worker may still be active")
                for row in sessions:
                    sid = row["sessionId"]
                    for attendance in all_items(tables["AttendanceTable"], "query", ConsistentRead=True,
                            KeyConditionExpression=Key("sessionId").eq(sid)):
                        tables["AttendanceTable"].delete_item(Key={"sessionId": sid, "studentId": attendance["studentId"]})
                    tables["SessionsTable"].delete_item(Key={"classId": cid, "sessionId": sid})
                for row in all_items(tables["StudentsTable"], "query", ConsistentRead=True,
                        KeyConditionExpression=Key("classId").eq(cid)):
                    tables["StudentsTable"].delete_item(Key={"classId": cid, "studentId": row["studentId"]})
                collection = info.get("collectionId")
                if collection != "facepass-" + cid:
                    raise ValueError("Unexpected QA collection identifier")
                try:
                    clients["rekognition"].delete_collection(CollectionId=collection)
                except clients["rekognition"].exceptions.ResourceNotFoundException:
                    pass
                tables["ClassesTable"].delete_item(Key={"classId": cid},
                    ConditionExpression="teacherId = :owner AND #name = :name",
                    ExpressionAttributeNames={"#name": "name"},
                    ExpressionAttributeValues={":owner": info["teacherId"], ":name": class_name})
            cleanup_step("remove synthetic class data and collection", remove_class_data)
        for key in photo_keys:
            cleanup_step("remove own synthetic upload or job", lambda key=key: clients["s3"].delete_object(Bucket=bucket, Key=key))
        for pool, username in users:
            def delete_user():
                try:
                    clients["cognito-idp"].admin_delete_user(UserPoolId=pool, Username=username)
                except clients["cognito-idp"].exceptions.UserNotFoundException:
                    pass
            cleanup_step("remove temporary QA user", delete_user)
    report["passed"] = sum(item["passed"] for item in report["checks"])
    report["total"] = len(report["checks"])
    report["allPassed"] = bool(report["checks"]) and all(item["passed"] for item in report["checks"] + report["cleanup"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-aws", action="store_true", help="Explicitly allow temporary QA resources and API requests")
    parser.add_argument("--profile", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--stack-name", required=True)
    parser.add_argument("--output", type=Path, default=Path("backend/.aws-sam/flow-check.json"))
    args = parser.parse_args()
    if not args.allow_aws:
        parser.error("No AWS calls made: --allow-aws is required")
    allowed = Path(__file__).resolve().parents[1] / "backend" / ".aws-sam"
    if not args.output.resolve().is_relative_to(allowed):
        parser.error("QA reports must remain in ignored backend/.aws-sam/")
    report = run(args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["allPassed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
