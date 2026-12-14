"""Opt-in acceptance through the deployed application using a consented local dataset.

Validation never opens an AWS session. Reports contain pseudonyms and counts only;
the private, ignored cleanup journal contains resource identifiers, never secrets.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import re
import secrets
import sys
import time
from urllib.parse import urlsplit
import uuid
import warnings

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from scripts.verify_aws_flow import all_items, exchange, https_origin, multipart
from backend.src.common.validators import is_valid_email
from backend.tools.evaluate_attendance import evaluate

STUDENT_ID = re.compile(r"S[0-9]{3,8}\Z")
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
COLUMNS = ("run_id", "student_id", "scenario", "photo_count", "expected_status",
           "predicted_status", "latency_ms")


def inside_file(root, value, *, relative=False):
    if not isinstance(value, (str, Path)) or not str(value):
        raise ValueError("A local input path is required")
    path = Path(value)
    if relative and path.is_absolute():
        raise ValueError("Photo paths must be relative to the dataset root")
    path = (root / path).resolve(strict=True) if not path.is_absolute() else path.resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Inputs must be regular files inside the dataset root")
    return path


def jpeg_bytes(path):
    """Bound reads and validate both the JPEG container and decoded pixel data."""
    from PIL import Image
    with path.open("rb") as source:
        photo = source.read(5 * 1024 * 1024 + 1)
    if not 1000 <= len(photo) <= 5 * 1024 * 1024:
        raise ValueError("JPEG size must be 1000 bytes through 5 MiB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(photo)) as image:
                if image.format != "JPEG" or not 0 < image.width * image.height <= 20_000_000:
                    raise ValueError("Only JPEG images up to 20 megapixels are accepted")
                image.verify()
            with Image.open(io.BytesIO(photo)) as image:
                image.load()
    except Exception as exc:
        raise ValueError("JPEG codec or pixel validation failed") from exc
    return photo


def validate_manifest(data_dir, manifest_path=None):
    root = Path(data_dir).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Dataset root must be a directory")
    manifest = inside_file(root, manifest_path if manifest_path is not None else "acceptance.json")
    if manifest.stat().st_size > 1_000_000:
        raise ValueError("Manifest exceeds 1 MB")
    try:
        data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Manifest must be UTF-8 JSON") from exc
    if (not isinstance(data, dict) or set(data) != {"consentConfirmed", "participants", "runs"}
            or data.get("consentConfirmed") is not True):
        raise ValueError("Manifest requires explicit consentConfirmed=true, participants and runs")
    participants, runs = data["participants"], data["runs"]
    if not isinstance(participants, list) or not 1 <= len(participants) <= 20:
        raise ValueError("Use 1..20 participants")
    if not isinstance(runs, list) or not 1 <= len(runs) <= 50:
        raise ValueError("Use 1..50 runs")
    digests, enrollment_hashes, roster, normalized = {}, set(), set(), []

    def photos(values, minimum, maximum):
        if not isinstance(values, list) or not minimum <= len(values) <= maximum:
            raise ValueError(f"Photo count must be {minimum}..{maximum}")
        paths = [inside_file(root, item, relative=True) for item in values]
        for path in paths:
            if path not in digests:
                digests[path] = hashlib.sha256(jpeg_bytes(path)).hexdigest()
        if len({digests[path] for path in paths}) != len(paths):
            raise ValueError("A photo set must not contain exact duplicate images")
        return paths

    for item in participants:
        if not isinstance(item, dict) or set(item) != {"id", "enrollment"}:
            raise ValueError("Participant fields must be id and enrollment")
        sid = item["id"]
        if not isinstance(sid, str) or not STUDENT_ID.fullmatch(sid) or sid in roster:
            raise ValueError("Participant IDs must be unique S followed by 3..8 digits")
        paths = photos(item["enrollment"], 2, 3)
        hashes = {digests[path] for path in paths}
        if hashes & enrollment_hashes:
            raise ValueError("Enrollment photos must not be reused across participants")
        enrollment_hashes.update(hashes)
        roster.add(sid)
        normalized.append({"id": sid, "enrollment": paths})
    normalized_runs, run_ids = [], set()
    for item in runs:
        if (not isinstance(item, dict) or not {"id", "scenario", "photos", "expectedPresent"}.issubset(item)
                or set(item) - {"id", "scenario", "photos", "expectedPresent", "expectedUnknownCount"}):
            raise ValueError("Invalid run fields")
        if any(not isinstance(item[key], str) or not LABEL.fullmatch(item[key]) for key in ("id", "scenario")):
            raise ValueError("Run ID and scenario must be safe anonymous labels")
        if item["id"] in run_ids:
            raise ValueError("Run IDs must be unique")
        expected = item["expectedPresent"]
        if (not isinstance(expected, list) or not all(isinstance(sid, str) for sid in expected)
                or len(expected) != len(set(expected)) or not set(expected).issubset(roster)):
            raise ValueError("expectedPresent must contain unique roster IDs")
        unknown = item.get("expectedUnknownCount")
        if "expectedUnknownCount" in item and (type(unknown) is not int or not 0 <= unknown <= 60):
            raise ValueError("expectedUnknownCount must be an integer from 0..60")
        paths = photos(item["photos"], 1, 4)
        if any(digests[path] in enrollment_hashes for path in paths):
            raise ValueError("Evaluation photos must differ from every enrollment photo")
        run_ids.add(item["id"])
        run = {"id": item["id"], "scenario": item["scenario"], "photos": paths,
               "expectedPresent": list(expected)}
        if "expectedUnknownCount" in item:
            run["expectedUnknownCount"] = unknown
        normalized_runs.append(run)
    return {"consentConfirmed": True, "participants": normalized, "runs": normalized_runs,
            "_digests": digests, "_root": root}


def guard_output_dir(output_dir, repo_root=REPO_ROOT):
    root = Path(repo_root).resolve()
    candidate = Path(output_dir).resolve()
    allowed = (root / "evaluation-results", root / "backend" / ".aws-sam")
    if not any(candidate != base and candidate.is_relative_to(base) for base in allowed):
        raise ValueError("Output must be a run directory inside ignored evaluation-results/ or backend/.aws-sam/")
    return candidate


def normalize_predictions(result, roster_ids):
    if not isinstance(result, dict):
        raise ValueError("Scan result must be an object")
    roster, predictions = set(roster_ids), {}
    for group in ("present", "uncertain", "absent"):
        records = result.get(group)
        if not isinstance(records, list):
            raise ValueError("Scan result must contain all three prediction groups")
        for row in records:
            sid = row.get("studentId") if isinstance(row, dict) else None
            if not isinstance(sid, str) or sid not in roster or sid in predictions:
                raise ValueError("Prediction groups must cover the roster exactly once")
            if row.get("status", group) != group:
                raise ValueError("Prediction status conflicts with its group")
            predictions[sid] = group
    if set(predictions) != roster:
        raise ValueError("Prediction groups must cover the roster exactly once")
    return predictions


def observations_for_run(run, predictions, latency_ms):
    if not math.isfinite(latency_ms) or latency_ms < 0:
        raise ValueError("Latency must be finite and nonnegative")
    return [{"run_id": run["id"], "student_id": sid, "scenario": run["scenario"],
             "photo_count": str(len(run["photos"])),
             "expected_status": "present" if sid in run["expectedPresent"] else "absent",
             "predicted_status": status, "latency_ms": str(round(latency_ms, 3))}
            for sid, status in sorted(predictions.items())]


def summarize_attempts(attempts, observations):
    success = sum(item.get("status") == "success" for item in attempts)
    executed = sum(item.get("status") != "not_attempted" for item in attempts)
    return {"planned_count": len(attempts), "attempt_count": executed, "success_count": success,
            "error_count": executed - success, "not_attempted_count": len(attempts) - executed,
            "executed_count": executed,
            "success_rate": round(success / executed, 4) if executed else None,
            "planned_completion_rate": round(success / len(attempts), 4) if attempts else None,
            "accuracy": evaluate(observations) if observations else None}


class HTTPFailure(RuntimeError):
    pass


class ApplicationAcceptance:
    def __init__(self, args, plan, output_dir, run_id):
        self.args, self.plan, self.output_dir = args, plan, output_dir
        self.clients, self.tables, self.keys = {}, {}, set()
        self.api = self.bucket = self.pool = self.token = self.class_id = None
        self.username = f"facepass-acceptance-{run_id}@example.invalid"
        self.owner = self.username
        self.class_name = "DEMO Application acceptance " + run_id
        self.user_may_exist = self.class_may_exist = False
        self.observations = []
        self.report = {"runId": run_id, "mode": "actual_application", "workflowPassed": False,
            "acceptanceDecision": "needs_group_thresholds_and_real_world_protocol",
            "scope": "Consented dataset application workflow; no real-class accuracy claim.",
            "attemptScope": "Executed scan runs; unattempted plans reported separately; confirmation/export errors block workflowPassed",
            "latencyScope": "POST scan through terminal result, including polling intervals",
            "httpEvents": [], "enrollment": [], "cleanup": [], "runs": [
                {"run_id": run["id"], "scenario": run["scenario"], "photo_count": len(run["photos"]),
                 "status": "not_attempted", "latency_ms": None, "confirmation": "not_requested"} for run in plan["runs"]]}
        self.journal = {"runId": run_id, "qaUsername": self.username, "owner": self.owner,
                        "className": self.class_name, "phase": "prevalidated", "runs": []}
        self.checkpoint()

    def checkpoint(self, phase=None):
        if phase:
            self.journal["phase"] = phase
        self.journal["knownPhotoKeys"] = sorted(self.keys)
        target = guard_output_dir(self.output_dir) / "cleanup-journal.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.journal, indent=2) + "\n", encoding="utf-8")
        temporary.replace(target)

    def call(self, path, stage, *, method="GET", body=None, timeout=15, events=None):
        event = {"stage": stage}
        target = self.report["httpEvents"] if events is None else events
        target.append(event)
        try:
            status, payload = exchange(self.api + "/api" + path, method, self.token,
                json.dumps(body).encode() if body is not None else None, timeout=timeout)
            event["httpStatus"] = status
            if status >= 400:
                event["errorType"] = "HTTPFailure"
            return status, payload
        except Exception as exc:
            event["errorType"] = type(exc).__name__
            raise

    @staticmethod
    def expect(status, expected):
        if status != expected:
            raise HTTPFailure("Unexpected application HTTP status")

    def upload(self, route, key, path, events):
        # Record the deterministic owned key before any ambiguous upload request.
        self.keys.add(key)
        self.checkpoint()
        status, upload = self.call(route, "presign", events=events)
        self.expect(status, 200)
        post = upload.get("presignedPost", {})
        endpoint = urlsplit(post.get("url", ""))
        if (endpoint.scheme != "https" or endpoint.username or endpoint.password or endpoint.port
                or endpoint.query or endpoint.fragment or (endpoint.hostname, endpoint.path.rstrip("/")) not in
                ((f"{self.bucket}.s3.{self.args.region}.amazonaws.com", ""),
                 (f"s3.{self.args.region}.amazonaws.com", "/" + self.bucket))):
            raise ValueError("Presigned upload does not target the stack bucket")
        fields = post.get("fields", {})
        if upload.get("s3Key") != key or fields.get("key") != key or fields.get("Content-Type") != "image/jpeg":
            raise ValueError("Presigned upload does not match the owned JPEG key")
        checked_path = inside_file(self.plan["_root"], path)
        photo = jpeg_bytes(checked_path)
        if hashlib.sha256(photo).hexdigest() != self.plan["_digests"][path]:
            raise ValueError("Dataset photo changed after validation")
        body, content_type = multipart(fields, photo)
        event = {"stage": "upload"}
        events.append(event)
        try:
            # No application JWT is ever forwarded to S3.
            status, _ = exchange(post["url"], "POST", body=body, content_type=content_type)
            event["httpStatus"] = status
            if status not in (200, 201, 204):
                event["errorType"] = "HTTPFailure"
                raise HTTPFailure("Upload failed")
        except Exception as exc:
            event["errorType"] = type(exc).__name__
            raise

    def setup(self):
        import boto3
        from botocore.config import Config
        session = boto3.Session(profile_name=self.args.profile, region_name=self.args.region)
        config = Config(connect_timeout=3, read_timeout=10, retries={"total_max_attempts": 1})
        for service in ("cloudformation", "cognito-idp", "rekognition", "s3"):
            self.clients[service] = session.client(service, config=config)
        cfn, cognito = self.clients["cloudformation"], self.clients["cognito-idp"]
        outputs = {entry["OutputKey"]: entry["OutputValue"] for entry in
                   cfn.describe_stacks(StackName=self.args.stack_name)["Stacks"][0]["Outputs"]}
        self.api = https_origin(outputs["ApiUrl"], self.args.region)
        self.bucket, self.pool = outputs["PhotoBucketName"], outputs["UserPoolId"]
        client_id = outputs["UserPoolClientId"]
        database = session.resource("dynamodb", config=config)
        for page in cfn.get_paginator("list_stack_resources").paginate(StackName=self.args.stack_name):
            for row in page["StackResourceSummaries"]:
                if row["LogicalResourceId"] in ("ClassesTable", "StudentsTable", "SessionsTable", "AttendanceTable"):
                    self.tables[row["LogicalResourceId"]] = database.Table(row["PhysicalResourceId"])
        if len(self.tables) != 4:
            raise ValueError("Cannot identify all cleanup tables")
        self.journal["userPoolId"] = self.pool
        self.user_may_exist = True
        self.checkpoint("creating_qa_user")
        password = "Aa1!" + secrets.token_urlsafe(32)
        created = cognito.admin_create_user(UserPoolId=self.pool, Username=self.username,
            TemporaryPassword=password, MessageAction="SUPPRESS",
            UserAttributes=[{"Name": "email", "Value": self.username}])
        attributes = {row["Name"]: row["Value"] for row in created["User"]["Attributes"]}
        # Same identity precedence as common.auth.get_teacher_id.
        self.owner = attributes.get("email") or created["User"].get("Username") or attributes["sub"]
        if self.owner != self.username:
            raise ValueError("Unexpected disposable QA owner identity")
        self.journal["owner"] = self.owner
        self.checkpoint("authenticating")
        auth = cognito.initiate_auth(ClientId=client_id, AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": self.username, "PASSWORD": password})
        if auth.get("ChallengeName") != "NEW_PASSWORD_REQUIRED":
            raise ValueError("Disposable user did not require a password change")
        auth = cognito.respond_to_auth_challenge(ClientId=client_id, ChallengeName="NEW_PASSWORD_REQUIRED",
            Session=auth["Session"], ChallengeResponses={
                "USERNAME": auth.get("ChallengeParameters", {}).get("USER_ID_FOR_SRP", self.username),
                "NEW_PASSWORD": "Aa1!" + secrets.token_urlsafe(32)})
        self.token = auth.get("AuthenticationResult", {}).get("IdToken")
        if not isinstance(self.token, str) or not self.token:
            raise ValueError("No disposable QA token issued")
        self.class_may_exist = True
        self.checkpoint("creating_class")
        status, payload = self.call("/classes", "create_class", method="POST", body={"name": self.class_name})
        self.expect(status, 201)
        info = payload["class"]
        if info.get("teacherId") != self.owner or info.get("name") != self.class_name:
            raise ValueError("Class ownership verification failed")
        self.class_id = info["classId"]
        if not isinstance(self.class_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", self.class_id):
            raise ValueError("Invalid application class identifier")
        if info.get("collectionId") != "facepass-" + self.class_id:
            raise ValueError("Unexpected class collection identifier")
        self.journal.update(classId=self.class_id, collectionId=info["collectionId"])
        self.checkpoint("enrolling")

    def enroll(self):
        safe_owner = "".join(c if c.isalnum() or c in "-_." else "_" for c in self.owner)
        for participant in self.plan["participants"]:
            sid, paths = participant["id"], participant["enrollment"]
            record = {"student_id": sid, "photo_count": len(paths), "status": "started", "httpEvents": []}
            self.report["enrollment"].append(record)
            events = record["httpEvents"]
            try:
                status, _ = self.call(f"/classes/{self.class_id}/students", "add_student", method="POST",
                    body={"studentId": sid, "fullName": sid, "email": self.args.recipient or ""}, events=events)
                self.expect(status, 201)
                operation = str(uuid.uuid4())
                self.journal["enrollment"] = {"studentId": sid, "operationId": operation, "phase": "uploading"}
                self.checkpoint()
                keys = []
                for index, path in enumerate(paths):
                    key = f"enrollments/{safe_owner}/{self.class_id}/{sid}/{operation}/{index}.jpg"
                    keys.append(key)
                    self.upload(f"/classes/{self.class_id}/students/{sid}/enrollment-url?operationId={operation}&sampleIndex={index}",
                                key, path, events)
                self.journal["enrollment"]["phase"] = "processing"
                self.checkpoint()
                status, payload = self.call(f"/classes/{self.class_id}/students/{sid}/enroll", "enroll", method="POST",
                    body={"operationId": operation, "s3Keys": keys, "consentAgreed": True,
                          "consentVersion": "2026-12-03", "consentAt": datetime.now(timezone.utc).isoformat()},
                    timeout=40, events=events)
                self.expect(status, 200)
                photo_results = payload.get("photoResults")
                if (payload.get("registeredCount") != len(paths) or payload.get("rawPhotoPurged") is not True
                        or not isinstance(photo_results, list) or len(photo_results) != len(paths)
                        or any(row.get("registered") is not True or row.get("rawPhotoPurged") is not True
                               for row in photo_results)):
                    raise ValueError("Enrollment registration or raw-photo purge verification failed")
                status, roster = self.call(f"/classes/{self.class_id}/students", "verify_student", events=events)
                self.expect(status, 200)
                student = next((row for row in roster.get("students", []) if row.get("studentId") == sid), {})
                face_count = len(student.get("faceIds", []))
                if face_count != len(paths):
                    raise ValueError("Stored enrollment template count does not match enrolled photos")
                record.update(status="success", registered_count=len(paths), face_id_count=face_count, rawPhotoPurged=True)
                self.journal["enrollment"]["phase"] = "complete"
                self.checkpoint()
            except Exception as exc:
                record.update(status="error", errorType=type(exc).__name__)
                raise

    def scan_run(self, run, record):
        events = record["httpEvents"] = []
        record["status"] = "started"
        upload_id = str(uuid.uuid4())
        session_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"facepass:{len(self.class_id)}:{self.class_id}:{upload_id}"))
        safe_owner = "".join(c if c.isalnum() or c in "-_." else "_" for c in self.owner)
        journal_run = {"runId": run["id"], "uploadId": upload_id, "sessionId": session_id, "phase": "uploading"}
        self.journal["runs"].append(journal_run)
        self.checkpoint("scanning")
        started = None
        scan_completed = False
        try:
            keys = []
            for index, path in enumerate(run["photos"]):
                key = f"attendance/{safe_owner}/{self.class_id}/{upload_id}/{index}.jpg"
                keys.append(key)
                self.upload(f"/classes/{self.class_id}/attendance/upload-url?sessionId={upload_id}&sampleIndex={index}",
                            key, path, events)
            self.keys.add(f"scan-jobs/{safe_owner}/{self.class_id}/{upload_id}.json")
            journal_run["phase"] = "queued"
            self.checkpoint()
            started = time.monotonic()
            deadline = started + 150
            status, payload = self.call(f"/classes/{self.class_id}/attendance/scan", "scan", method="POST",
                body={"sessionId": upload_id, "s3Keys": keys}, events=events)
            self.expect(status, 202)
            if payload.get("sessionId") != session_id:
                raise ValueError("Queued result is not the canonical scoped session UUID")
            while time.monotonic() < deadline:
                status, payload = self.call(f"/classes/{self.class_id}/attendance/{session_id}/result", "poll",
                    timeout=max(.1, min(15, deadline - time.monotonic())), events=events)
                if status != 202:
                    break
                time.sleep(max(0, min(1.5, deadline - time.monotonic())))
            if status == 202:
                raise TimeoutError("Scan did not reach a terminal state within 150 seconds")
            self.expect(status, 200)
            latency = (time.monotonic() - started) * 1000
            if (payload.get("sessionId") != session_id or payload.get("photoCount") != len(run["photos"])
                    or payload.get("rawPhotoPurged") is not True):
                raise ValueError("Scan identity, photo count or raw-photo purge verification failed")
            predictions = normalize_predictions(payload, [item["id"] for item in self.plan["participants"]])
            unknown_count = payload.get("summary", {}).get("unknownCount")
            if type(unknown_count) is not int or unknown_count < 0:
                raise ValueError("Scan unknown count is invalid")
            flags = payload.get("reviewFlags")
            if not isinstance(flags, list):
                raise ValueError("Scan review flags are missing")
            rows = observations_for_run(run, predictions, latency)
            # Persist predictions before confirmation or any human review.
            self.observations.extend(rows)
            self.write_observations()
            matches = all(row["expected_status"] == row["predicted_status"] for row in rows)
            unknown_matches = None if "expectedUnknownCount" not in run else unknown_count == run["expectedUnknownCount"]
            record.update(status="success", latency_ms=round(latency, 3), rawPhotoPurged=True,
                unknown_count=unknown_count, unknown_count_matches=unknown_matches,
                predictions_match_ground_truth=matches, review_flag_count=len(flags),
                requires_human_review=bool(flags) or "uncertain" in predictions.values() or not matches or unknown_matches is False)
            scan_completed = True
            journal_run["phase"] = "complete"
            self.checkpoint()
            if self.args.confirm:
                if record["requires_human_review"]:
                    record["confirmation"] = "requires_human_review"
                else:
                    journal_run["phase"] = "confirming"
                    self.checkpoint()
                    status, confirmed = self.call(f"/classes/{self.class_id}/attendance/{session_id}/confirm", "confirm",
                        method="POST", body={"records": [{"studentId": sid, "status": value}
                            for sid, value in sorted(predictions.items())], "reviewedFlags": []}, timeout=40, events=events)
                    self.expect(status, 200)
                    if confirmed.get("sessionStatus") != "confirmed":
                        raise ValueError("Confirmation did not complete")
                    records = confirmed.get("records", [])
                    confirmed_predictions = {row.get("studentId"): row.get("status") for row in records}
                    if (len(records) != len(predictions) or confirmed_predictions != predictions
                            or any(row.get("email") != self.args.recipient for row in records)):
                        raise ValueError("Confirmation recipient did not match the explicitly supplied test address")
                    email_states = [row.get("emailStatus") for row in records if row.get("status") == "absent"]
                    record["mail"] = {"sent": email_states.count("sent"), "failed": email_states.count("failed"),
                                      "pending": sum(value in ("pending", "processing", "delivery_unknown") for value in email_states)}
                    record["confirmation"] = "confirmed"
                    journal_run["phase"] = "confirmed"
                    self.checkpoint()
                    if self.args.export_csv:
                        status, exported = self.call(f"/classes/{self.class_id}/attendance/{session_id}/export", "export_csv", events=events)
                        self.expect(status, 200)
                        record["csv_bom_verified"] = isinstance(exported.get("csv"), str) and exported["csv"].startswith("\ufeff")
                        if not record["csv_bom_verified"]:
                            raise ValueError("Application CSV export is missing its UTF-8 BOM")
        except Exception as exc:
            # A failure never becomes an invented all-absent observation.
            if scan_completed:
                # Confirmation/export cannot invalidate already persisted pre-review
                # predictions, or change the scan latency's terminal boundary.
                record.update(followup_error_type=type(exc).__name__, confirmation="error")
            else:
                record.update(status="error", errorType=type(exc).__name__)
            if started is not None:
                if not scan_completed:
                    record["latency_ms"] = round((time.monotonic() - started) * 1000, 3)
            journal_run["phase"] = "needs_reconciliation" if started is not None else "failed_before_scan"
            self.checkpoint()

    def write_observations(self):
        with (guard_output_dir(self.output_dir) / "observations.csv").open("w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(self.observations)

    def cleanup(self):
        from boto3.dynamodb.conditions import Attr, Key
        cleanup_ok, owned = True, []

        def step(name, action):
            nonlocal cleanup_ok
            try:
                action()
                self.report["cleanup"].append({"name": name, "passed": True})
                return True
            except Exception as exc:
                cleanup_ok = False
                self.report["cleanup"].append({"name": name, "passed": False, "errorType": type(exc).__name__})
                return False

        if self.class_may_exist:
            def discover():
                owned.extend(all_items(self.tables["ClassesTable"], "scan", ConsistentRead=True,
                    FilterExpression=Attr("teacherId").eq(self.owner) & Attr("name").eq(self.class_name)))
                if self.class_id and not any(row.get("classId") == self.class_id for row in owned):
                    raise ValueError("Known QA class could not be safely rediscovered")
                if not self.class_id:
                    self.journal["discoveredClasses"] = [
                        {"classId": row["classId"], "collectionId": row.get("collectionId")} for row in owned]
                    raise RuntimeError("Ambiguous class creation requires reconciliation before deleting its QA owner")
            if not step("discover_owned_class", discover):
                self.checkpoint("cleanup_pending")
                return False
        # Inspect every owned partition before deleting anything. Active workers,
        # enrollment or uncertain mail delivery must retain their checkpoint.
        snapshots = []
        for info in owned:
            def inspect(info=info):
                cid = info["classId"]
                if (info.get("teacherId") != self.owner or info.get("name") != self.class_name
                        or info.get("collectionId") != "facepass-" + cid):
                    raise ValueError("Cleanup ownership guard failed")
                sessions = list(all_items(self.tables["SessionsTable"], "query", ConsistentRead=True,
                    KeyConditionExpression=Key("classId").eq(cid)))
                students = list(all_items(self.tables["StudentsTable"], "query", ConsistentRead=True,
                    KeyConditionExpression=Key("classId").eq(cid)))
                attendance = []
                if any(row.get("status") in ("queued", "scanning", "processing", "confirming") for row in sessions):
                    raise RuntimeError("Active session requires reconciliation")
                if any(row.get("enrollmentState") == "processing" or row.get("dataState") == "processing" for row in students):
                    raise RuntimeError("Active enrollment requires reconciliation")
                enrollment = self.journal.get("enrollment", {})
                if enrollment.get("phase") == "processing" and not any(
                        row.get("studentId") == enrollment["studentId"]
                        and row.get("enrollmentOperation") == enrollment["operationId"] for row in students):
                    raise RuntimeError("Ambiguous enrollment request requires reconciliation")
                for row in sessions:
                    records = list(all_items(self.tables["AttendanceTable"], "query", ConsistentRead=True,
                        KeyConditionExpression=Key("sessionId").eq(row["sessionId"])))
                    if any(item.get("emailStatus") in ("processing", "delivery_unknown") for item in records):
                        raise RuntimeError("Active or uncertain mail delivery requires reconciliation")
                    attendance.extend((row["sessionId"], item["studentId"]) for item in records)
                session_ids = {row["sessionId"] for row in sessions}
                if any(row.get("phase") in ("queued", "needs_reconciliation", "confirming")
                       and row["sessionId"] not in session_ids for row in self.journal["runs"]):
                    raise RuntimeError("Ambiguous scan request requires reconciliation")
                snapshots.append((info, sessions, students, attendance))
                self.journal.update(classId=cid, collectionId=info["collectionId"])
            step("inspect_owned_class", inspect)
        if not cleanup_ok:
            self.checkpoint("cleanup_pending")
            return False
        for info, sessions, students, attendance in snapshots:
            def remove(info=info, sessions=sessions, students=students, attendance=attendance):
                cid = info["classId"]
                for sid, student_id in attendance:
                    self.tables["AttendanceTable"].delete_item(Key={"sessionId": sid, "studentId": student_id})
                for row in sessions:
                    self.tables["SessionsTable"].delete_item(Key={"classId": cid, "sessionId": row["sessionId"]})
                for row in students:
                    self.tables["StudentsTable"].delete_item(Key={"classId": cid, "studentId": row["studentId"]})
                try:
                    self.clients["rekognition"].delete_collection(CollectionId=info["collectionId"])
                except self.clients["rekognition"].exceptions.ResourceNotFoundException:
                    pass
                self.tables["ClassesTable"].delete_item(Key={"classId": cid},
                    ConditionExpression="teacherId = :owner AND #name = :name",
                    ExpressionAttributeNames={"#name": "name"},
                    ExpressionAttributeValues={":owner": self.owner, ":name": self.class_name})
            step("remove_owned_class_data_and_collection", remove)
        if not cleanup_ok:
            self.checkpoint("cleanup_pending")
            return False
        for key in sorted(self.keys):
            step("remove_owned_photo_or_job", lambda key=key: self.clients["s3"].delete_object(Bucket=self.bucket, Key=key))
        if self.user_may_exist:
            def remove_user():
                try:
                    self.clients["cognito-idp"].admin_delete_user(UserPoolId=self.pool, Username=self.username)
                except self.clients["cognito-idp"].exceptions.UserNotFoundException:
                    pass
            step("remove_qa_user", remove_user)
        self.checkpoint("cleanup_completed" if cleanup_ok else "cleanup_pending")
        return cleanup_ok

    def run(self):
        completed, cleaned = False, False
        try:
            self.setup()
            self.enroll()
            for run, record in zip(self.plan["runs"], self.report["runs"]):
                self.scan_run(run, record)
            completed = True
        except Exception as exc:
            self.report["errorType"] = type(exc).__name__
        finally:
            try:
                cleaned = self.cleanup()
            except Exception as exc:
                self.report["cleanup"].append({"name": "cleanup", "passed": False, "errorType": type(exc).__name__})
                self.checkpoint("cleanup_pending")
            self.token = None
        self.write_observations()
        self.report.update(summarize_attempts(self.report["runs"], self.observations))
        self.report["followup_error_count"] = sum(bool(row.get("followup_error_type")) for row in self.report["runs"])
        self.report["cleanup_pending"] = not cleaned
        followups_ok = all(not row.get("followup_error_type")
            and (not self.args.confirm or row.get("confirmation") == "confirmed")
            and not row.get("mail", {}).get("failed") and not row.get("mail", {}).get("pending")
            for row in self.report["runs"])
        self.report["workflowPassed"] = completed and cleaned and self.report["error_count"] == 0 and followups_ok
        return self.report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--manifest", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--validate-only", action="store_true", help="Validate the entire local dataset without AWS calls")
    mode.add_argument("--allow-aws", action="store_true", help="Permit disposable AWS resources and application requests")
    parser.add_argument("--profile")
    parser.add_argument("--region")
    parser.add_argument("--stack-name")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--confirm", action="store_true", help="Confirm only correct predictions requiring no human review; can send DEMO mail")
    parser.add_argument("--recipient", help="Your explicitly authorized test mailbox; all pseudonymous students use this address")
    parser.add_argument("--export-csv", action="store_true", help="Check the application CSV BOM after confirmation; do not retain recipient-bearing CSV")
    args = parser.parse_args(argv)
    if args.allow_aws and not all((args.profile, args.region, args.stack_name)):
        parser.error("--allow-aws requires --profile, --region and --stack-name")
    if args.confirm and not args.recipient:
        parser.error("--confirm requires your explicit --recipient test mailbox")
    if args.recipient and (not args.confirm or not is_valid_email(args.recipient)):
        parser.error("--recipient requires --confirm and one explicit test email address")
    if args.export_csv and not args.confirm:
        parser.error("--export-csv requires --confirm")
    if args.validate_only and (args.confirm or args.export_csv):
        parser.error("Confirmation and export require --allow-aws")
    run_id = uuid.uuid4().hex
    try:
        output = guard_output_dir(args.output_dir or REPO_ROOT / "evaluation-results" / ("app-acceptance-" + run_id))
        # All inputs, hashes and JPEG decodes finish before any AWS session or resource.
        plan = validate_manifest(args.data_dir, args.manifest)
        output.mkdir(parents=True, exist_ok=False)
    except (OSError, ValueError) as exc:
        # Do not echo dataset paths, contents or external exception text.
        detail = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        parser.error("Local preflight failed: " + detail)
    if args.validate_only:
        report = {"mode": "validate_only", "validated": True, "awsCallsMade": False,
                  "participant_count": len(plan["participants"]), "run_count": len(plan["runs"]),
                  "workflowPassed": False,
                  "acceptanceDecision": "needs_group_thresholds_and_real_world_protocol"}
    else:
        report = ApplicationAcceptance(args, plan, output, run_id).run()
    (guard_output_dir(output) / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report.get("validated") or report.get("workflowPassed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
