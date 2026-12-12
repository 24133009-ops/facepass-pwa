"""Opt-in Lambda mail/checkpoint probe with a synthetic manual session and one explicit recipient."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
import uuid

import boto3
from botocore.config import Config


def run(args):
    report = {"scope": "Synthetic manual-session fixture: Lambda/SSM/SMTP and checkpoints only; face recognition and actual inbox receipt are not verified.",
              "runId": uuid.uuid4().hex[:16], "checks": [], "cleanup": []}
    tables = {}
    cid = "mailqa-" + report["runId"]
    sid, student = str(uuid.uuid4()), "DEMO001"
    owner = "mail-qa-" + report["runId"] + "@example.invalid"
    name = "[DEMO] FacePass - kiem tra mail, khong phai diem danh that"

    def check(label, passed):
        report["checks"].append({"name": label, "passed": bool(passed)})
        if not passed:
            raise RuntimeError("Mail probe expectation failed")

    try:
        session = boto3.Session(profile_name=args.profile, region_name=args.region)
        config = Config(connect_timeout=3, read_timeout=40, retries={"total_max_attempts": 1})
        cfn = session.client("cloudformation", config=config)
        physical = {r["LogicalResourceId"]: r.get("PhysicalResourceId")
                    for page in cfn.get_paginator("list_stack_resources").paginate(StackName=args.stack_name)
                    for r in page["StackResourceSummaries"]}
        db = session.resource("dynamodb", config=config)
        for logical in ("ClassesTable", "StudentsTable", "SessionsTable", "AttendanceTable"):
            tables[logical] = db.Table(physical[logical])
        metadata = session.client("ssm", config=config).describe_parameters(ParameterFilters=[
            {"Key": "Name", "Option": "BeginsWith", "Values": ["/facepass/gmail/"]}])["Parameters"]
        types = {p["Name"]: p["Type"] for p in metadata}
        check("both Gmail parameters are SecureString", all(types.get("/facepass/gmail/" + key) == "SecureString"
              for key in ("username", "app_password")))
        stamp = datetime.now(timezone.utc).isoformat()
        tables["ClassesTable"].put_item(Item={"classId": cid, "teacherId": owner, "name": name, "createdAt": stamp},
            ConditionExpression="attribute_not_exists(classId)")
        tables["StudentsTable"].put_item(Item={"classId": cid, "studentId": student, "fullName": "DEMO FacePass",
            "email": args.recipient, "faceIds": []}, ConditionExpression="attribute_not_exists(studentId)")
        tables["SessionsTable"].put_item(Item={"classId": cid, "sessionId": sid, "status": "draft", "startedAt": stamp,
            "expiresAt": int(time.time()) + 86400, "scanResult": {"present": [], "uncertain": [],
            "absent": [{"studentId": student, "status": "absent", "similarity": 0}], "reviewFlags": []}},
            ConditionExpression="attribute_not_exists(sessionId)")
        client = session.client("lambda", config=config)

        def invoke(suffix, method="POST", body=None):
            event = {"version": "2.0", "rawPath": f"/api/classes/{cid}/attendance/{sid}/{suffix}",
                     "requestContext": {"http": {"method": method}, "authorizer": {"jwt": {"claims": {"email": owner}}}},
                     "pathParameters": {"classId": cid, "sessionId": sid}, "body": json.dumps(body or {})}
            result = client.invoke(FunctionName=physical["AttendanceFunction"], InvocationType="RequestResponse",
                                   Payload=json.dumps(event).encode())
            stream = result["Payload"]
            try:
                payload = stream.read(1_000_001)
            finally:
                stream.close()
            if result.get("FunctionError") or len(payload) > 1_000_000:
                raise RuntimeError("Lambda probe invocation failed")
            response = json.loads(payload)
            return response["statusCode"], json.loads(response["body"])

        body = {"records": [{"studentId": student, "status": "absent", "email": "untrusted@example.invalid"}],
                "reviewedFlags": []}
        status, result = invoke("confirm", body=body)
        check("Lambda confirmation succeeds for synthetic manual fixture", status == 200)
        rows = result.get("records", [])
        mail_status = rows[0].get("emailStatus") if len(rows) == 1 else None
        report["emailStatus"] = mail_status
        check("Gmail accepts one demo email from Lambda", result.get("emailsDispatched") == 1 and mail_status == "sent")
        first = tables["AttendanceTable"].get_item(Key={"sessionId": sid, "studentId": student}, ConsistentRead=True)["Item"]
        check("recipient is resolved from server roster", first.get("email") == args.recipient)
        status, _ = invoke("confirm", body=body)
        after = tables["AttendanceTable"].get_item(Key={"sessionId": sid, "studentId": student}, ConsistentRead=True)["Item"]
        check("repeated confirmation preserves sent checkpoint", status == 200 and after.get("emailStatus") == "sent"
              and bool(first.get("emailSentAt")) and after.get("emailSentAt") == first["emailSentAt"])
        status, _ = invoke("retry-email", body={"studentId": student})
        check("retry rejects already-sent email", status == 400)
        status, exported = invoke("export", method="GET")
        check("confirmed synthetic session exports BOM CSV", status == 200 and exported.get("csv", "").startswith("\ufeff"))
    except Exception as exc:
        report["checks"].append({"name": "mail probe completes", "passed": False, "errorType": type(exc).__name__})
    finally:
        if len(tables) == 4:
            try:
                entry = tables["ClassesTable"].get_item(Key={"classId": cid}, ConsistentRead=True).get("Item")
                if entry:
                    if entry.get("teacherId") != owner or entry.get("name") != name:
                        raise RuntimeError("Fixture ownership mismatch; preserve data")
                    state = tables["SessionsTable"].get_item(Key={"classId": cid, "sessionId": sid}, ConsistentRead=True).get("Item", {})
                    attendance = tables["AttendanceTable"].get_item(Key={"sessionId": sid, "studentId": student}, ConsistentRead=True).get("Item", {})
                    if state.get("status") == "confirming" or attendance.get("emailStatus") in ("processing", "delivery_unknown"):
                        raise RuntimeError("Unsettled delivery; retain checkpoint for reconciliation")
                    tables["AttendanceTable"].delete_item(Key={"sessionId": sid, "studentId": student})
                    tables["SessionsTable"].delete_item(Key={"classId": cid, "sessionId": sid})
                    tables["StudentsTable"].delete_item(Key={"classId": cid, "studentId": student})
                    tables["ClassesTable"].delete_item(Key={"classId": cid}, ConditionExpression="teacherId = :owner",
                        ExpressionAttributeValues={":owner": owner})
                report["cleanup"].append({"name": "remove only this synthetic mail fixture", "passed": True})
            except Exception:
                report["cleanup"].append({"name": "remove only this synthetic mail fixture", "passed": False})
    report["passed"] = sum(item["passed"] for item in report["checks"])
    report["total"] = len(report["checks"])
    report["allPassed"] = bool(report["checks"]) and all(item["passed"] for item in report["checks"] + report["cleanup"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-aws", action="store_true")
    parser.add_argument("--profile", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--stack-name", required=True)
    parser.add_argument("--recipient", required=True)
    parser.add_argument("--output", type=Path, default=Path("backend/.aws-sam/mail-check.json"))
    args = parser.parse_args()
    if not args.allow_aws:
        parser.error("No AWS calls made: --allow-aws is required; this probe sends a real demo email")
    if not re.fullmatch(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", args.recipient):
        parser.error("Invalid explicit test recipient")
    allowed = Path(__file__).resolve().parents[1] / "backend" / ".aws-sam"
    if not args.output.resolve().is_relative_to(allowed):
        parser.error("Reports must stay in ignored backend/.aws-sam/")
    report = run(args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["allPassed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
