"""Opt-in Rekognition experiment. --mock is offline; reports contain aggregate counts only."""
import argparse
from collections import defaultdict
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import uuid
import warnings

CONDITIONS = ("lighting", "distance", "angle", "glasses", "mask")
LABELS = {"lighting": {"normal", "low", "backlit"}, "distance": {"near", "medium", "far"},
          "angle": {"front", "left", "right", "up", "down"}, "glasses": {"yes", "no"}, "mask": {"yes", "no"}}


def divide(top, bottom):
    return round(top / bottom, 6) if bottom else None


def metrics(observations, threshold):
    tp = fp = fn = negative = false_accept = genuine = false_reject = 0
    unannotated = accepted_unannotated = 0
    for row in observations:
        score = float(row["similarity"])
        if not math.isfinite(score) or not 0 <= score <= 100:
            raise ValueError("Invalid similarity")
        accepted = bool(row.get("predicted")) and score >= threshold
        known_sample = row.get("source", "ground_truth") != "unannotated_detection"
        enrolled = known_sample and row["enrolled"]
        correct = enrolled and accepted and row["predicted"] == row["expected"]
        tp += int(correct)
        fp += int(accepted and not correct)
        fn += int(enrolled and not correct)
        genuine += int(enrolled)
        negative += int(known_sample and not enrolled)
        false_accept += int(known_sample and not enrolled and accepted)
        false_reject += int(enrolled and not accepted)
        unannotated += int(not known_sample)
        accepted_unannotated += int(not known_sample and accepted)
    return {"TP": tp, "FP": fp, "FN": fn, "precision": divide(tp, tp + fp),
            "recall": divide(tp, tp + fn), "FAR": divide(false_accept, negative),
            "FRR": divide(false_reject, genuine), "negative_samples": negative,
            "genuine_samples": genuine, "unannotated_detections": unannotated,
            "accepted_unannotated_detections": accepted_unannotated}


def report(rows, mode, elapsed, operations):
    from_threshold = []
    for threshold in range(70, 100):
        groups = defaultdict(list)
        for row in rows:
            for condition in CONDITIONS:
                groups[(condition, row.get(condition, "unspecified"))].append(row)
        from_threshold.append({"threshold": threshold, **metrics(rows, threshold),
            "conditions": [{"dimension": dimension, "value": value, **metrics(group, threshold)}
                           for (dimension, value), group in sorted(groups.items())]})
    return {"mode": mode, "status": "completed", "real_class_validation": "not_measured" if mode == "mock" else "operator_must_document_dataset",
            "scope": "Standalone Rekognition experiment; application enrollment, async multi-photo attendance, review, confirmation and mail are not verified.",
            "elapsed_seconds": round(elapsed, 3),
            "operations": operations, "threshold_sweep": from_threshold}


def safe_file(root, relative):
    result = (root / relative).resolve()
    if not result.is_relative_to(root.resolve()) or not result.is_file():
        raise ValueError("Dataset path must reference a file inside dataset root")
    return result


def load_ground_truth(root):
    with (root / "ground_truth.csv").open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))
    if not rows:
        raise ValueError("Empty ground truth")
    seen = set()
    for row in rows:
        if not all(row.get(key) for key in ("photo", "face_id", "student_id", "enrolled", *CONDITIONS)):
            raise ValueError("Missing ground truth fields")
        if any(row[key] not in LABELS[key] for key in CONDITIONS):
            raise ValueError("Use documented anonymous condition labels")
        key = row["photo"], row["face_id"]
        if key in seen or row["enrolled"] not in ("true", "false"):
            raise ValueError("Duplicate face or invalid enrollment flag")
        seen.add(key)
        row["enrolled"] = row["enrolled"] == "true"
        row["box"] = {key: float(row[key]) for key in ("Left", "Top", "Width", "Height")}
        box = row["box"]
        if (not all(math.isfinite(v) and 0 <= v <= 1 for v in box.values())
                or box["Width"] <= 0 or box["Height"] <= 0
                or box["Left"] + box["Width"] > 1 or box["Top"] + box["Height"] > 1):
            raise ValueError("Bounding boxes must be normalized and inside image")
        safe_file(root, row["photo"])
    return rows


def iou(a, b):
    intersection = max(0, min(a["Left"] + a["Width"], b["Left"] + b["Width"]) - max(a["Left"], b["Left"]))
    intersection *= max(0, min(a["Top"] + a["Height"], b["Top"] + b["Height"]) - max(a["Top"], b["Top"]))
    union = a["Width"] * a["Height"] + b["Width"] * b["Height"] - intersection
    return intersection / union if union else 0


def align(truth, predictions):
    # One-to-one IoU assignment; missing detections stay in the denominator.
    pairs = sorted(((iou(t["box"], p["box"]), ti, pi) for ti, t in enumerate(truth)
                    for pi, p in enumerate(predictions)), reverse=True)
    assigned, used = {}, set()
    for overlap, ti, pi in pairs:
        if overlap >= 0.5 and ti not in assigned and pi not in used:
            assigned[ti] = predictions[pi]
            used.add(pi)
    observations = []
    for ti, row in enumerate(truth):
        prediction = assigned.get(ti, {})
        observations.append({**{key: row[key] for key in CONDITIONS}, "source": "ground_truth", "expected": row["student_id"],
            "enrolled": row["enrolled"], "predicted": prediction.get("student_id"),
            "similarity": prediction.get("similarity", 0)})
    # Unannotated detections accepted as an identity are false positives as well.
    for pi, prediction in enumerate(predictions):
        if pi not in used:
            observations.append({"source": "unannotated_detection", "expected": None, "enrolled": False,
                "predicted": prediction.get("student_id"), "similarity": prediction.get("similarity", 0),
                **{key: "unannotated_detection" for key in CONDITIONS}})
    return observations


def jpeg_bytes(path, expected_digest=None):
    """Apply bounded offline JPEG validation before any AWS client is constructed."""
    from PIL import Image
    import io

    with path.open("rb") as stream:
        data = stream.read(5 * 1024 * 1024 + 1)
    if not 1000 <= len(data) <= 5 * 1024 * 1024 or not data.startswith(b"\xff\xd8\xff"):
        raise ValueError("Dataset requires bounded JPEG files")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(data)) as image:
            if image.format != "JPEG" or image.width * image.height > 20_000_000:
                raise ValueError("Dataset image format or pixel count is invalid")
            image.verify()
    digest = hashlib.sha256(data).hexdigest()
    if expected_digest is not None and digest != expected_digest:
        raise ValueError("Dataset changed after validation")
    return data, digest


def validate_dataset(root):
    """Validate every used file and split before cloud access; retain private paths only in memory."""
    root = root.resolve()
    truth = load_ground_truth(root)
    enrollment_root = (root / "enrollment").resolve()
    if not enrollment_root.is_relative_to(root):
        raise ValueError("Enrollment files must stay inside dataset root")
    identities = {}
    for row in truth:
        identity = row["student_id"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", identity):
            raise ValueError("Use pseudonymous dataset identifiers without path separators")
        if identity in identities and identities[identity] != row["enrolled"]:
            raise ValueError("An identity has contradictory enrollment labels")
        identities[identity] = row["enrolled"]
    enrollment, queries, enrollment_hashes, query_hashes = {}, {}, set(), set()
    for identity in sorted(key for key, enrolled in identities.items() if enrolled):
        directory = (enrollment_root / identity).resolve()
        if not directory.is_relative_to(enrollment_root) or not directory.is_dir():
            raise ValueError("Invalid enrollment directory")
        images = sorted(p for p in directory.glob("*") if p.suffix.lower() in (".jpg", ".jpeg"))
        if not 2 <= len(images) <= 3:
            raise ValueError("Each enrolled identity requires 2..3 JPEG samples")
        enrollment[identity] = []
        for image in images:
            path = safe_file(enrollment_root, image.relative_to(enrollment_root))
            _, digest = jpeg_bytes(path)
            if digest in enrollment_hashes:
                raise ValueError("Duplicate enrollment image content")
            enrollment_hashes.add(digest)
            enrollment[identity].append((path, digest))
    for photo in sorted({row["photo"] for row in truth}):
        path = safe_file(root, photo)
        _, digest = jpeg_bytes(path)
        if digest in enrollment_hashes:
            raise ValueError("Enrollment and query image content must be independent")
        query_hashes.add(digest)
        queries[photo] = path, digest
    return {"truth": truth, "enrollment": enrollment, "queries": queries, "summary": {
        "enrolled_identities": len(enrollment), "enrollment_images": len(enrollment_hashes),
        "query_images": len(queries), "unique_query_images": len(query_hashes), "ground_truth_faces": len(truth)}}


def write_json(path, value, exclusive=False):
    """Create owner-only journals or atomically update reports without partial JSON."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if exclusive:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            json.dump(value, target, ensure_ascii=False, indent=2)
            target.write("\n")
        return
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                prefix=".facepass-eval-", delete=False) as target:
            temporary = Path(target.name)
            json.dump(value, target, ensure_ascii=False, indent=2)
            target.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def live(root, profile, region, journal_path=None):
    plan = validate_dataset(root)
    import boto3
    from botocore.config import Config
    from PIL import Image
    import io

    truth = plan["truth"]
    collection = f"facepass-eval-{uuid.uuid4().hex}"
    journal = {"collection_id": collection, "status": "prepared", "cleanup": "not_attempted"}
    if journal_path is not None:
        write_json(journal_path, journal, exclusive=True)
    counts = defaultdict(int)
    identity_map = {identity: hashlib.sha256(identity.encode()).hexdigest() for identity in plan["enrollment"]}
    cleanup_owned, original_error = False, None
    try:
        client = boto3.Session(profile_name=profile, region_name=region).client("rekognition",
            config=Config(connect_timeout=3, read_timeout=10, retries={"total_max_attempts": 1}))
        journal["status"] = "create_requested"
        if journal_path is not None:
            write_json(journal_path, journal)
        cleanup_owned = True  # A create timeout can still mean the unique collection was created.
        try:
            client.create_collection(CollectionId=collection)
        except Exception as exc:
            if getattr(exc, "response", {}).get("Error", {}).get("Code") == "ResourceAlreadyExistsException":
                cleanup_owned = False
                journal["cleanup"] = "preserved_preexisting"
            raise
        journal["status"] = "created"
        if journal_path is not None:
            write_json(journal_path, journal)
        for identity, pseudonym in identity_map.items():
            for path, digest in plan["enrollment"][identity]:
                image, _ = jpeg_bytes(path, digest)
                detected = client.detect_faces(Image={"Bytes": image}, Attributes=["ALL"])
                counts["DetectFaces"] += 1
                if len(detected.get("FaceDetails", [])) != 1:
                    raise ValueError("Enrollment must contain exactly one face")
                response = client.index_faces(CollectionId=collection, Image={"Bytes": image},
                    ExternalImageId=pseudonym, MaxFaces=1, QualityFilter="AUTO")
                counts["IndexFaces"] += 1
                if len(response.get("FaceRecords", [])) != 1:
                    raise ValueError("Enrollment rejected; experiment incomplete")
        observations = []
        for photo, (path, digest) in plan["queries"].items():
            data, _ = jpeg_bytes(path, digest)
            detected = client.detect_faces(Image={"Bytes": data})["FaceDetails"]
            counts["DetectFaces"] += 1
            predictions = []
            with Image.open(io.BytesIO(data)) as image:
                for face in detected:
                    box = face["BoundingBox"]
                    width, height = image.size
                    crop = image.crop((max(0, int((box["Left"] - .2 * box["Width"]) * width)),
                        max(0, int((box["Top"] - .2 * box["Height"]) * height)),
                        min(width, int((box["Left"] + 1.2 * box["Width"]) * width)),
                        min(height, int((box["Top"] + 1.2 * box["Height"]) * height))))
                    buffer = io.BytesIO()
                    crop.convert("RGB").save(buffer, format="JPEG", quality=95)
                    response = client.search_faces_by_image(CollectionId=collection,
                        Image={"Bytes": buffer.getvalue()}, FaceMatchThreshold=70, MaxFaces=100)
                    counts["SearchFacesByImage"] += 1
                    matches = response.get("FaceMatches", [])
                    best = matches[0] if matches else {}
                    match_id = best.get("Face", {}).get("ExternalImageId")
                    student = next((key for key, value in identity_map.items() if value == match_id), None)
                    predictions.append({"box": face["BoundingBox"], "student_id": student,
                                        "similarity": best.get("Similarity", 0)})
            observations.extend(align([r for r in truth if r["photo"] == photo], predictions))
        journal["status"] = "completed"
        return observations, dict(counts)
    except BaseException as exc:
        original_error = exc
        journal["status"] = "failed"
        raise
    finally:
        cleanup_error = None
        if cleanup_owned:
            try:
                client.delete_collection(CollectionId=collection)
                journal["cleanup"] = "deleted"
            except Exception as exc:
                if getattr(exc, "response", {}).get("Error", {}).get("Code") == "ResourceNotFoundException":
                    journal["cleanup"] = "not_found"
                else:
                    cleanup_error = exc
                    journal["cleanup"] = "failed"
                    if original_error is None:
                        journal["status"] = "cleanup_failed"
        try:
            if journal_path is not None:
                write_json(journal_path, journal)
        except Exception:
            if original_error is None and cleanup_error is None:
                raise
        if original_error is None and cleanup_error is not None:
            raise cleanup_error


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mock", action="store_true", help="Offline synthetic self-check; no photos or AWS")
    parser.add_argument("--validate-only", action="store_true", help="Validate local JPEG files and split; no AWS access")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--allow-aws", action="store_true", help="Explicitly allow billable calls and a temporary collection")
    parser.add_argument("--profile", default="facepass")
    parser.add_argument("--region", default="ap-southeast-1")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--journal", type=Path, help="Private, new cleanup journal; default is a unique output sibling")
    args = parser.parse_args(argv)
    started = time.monotonic()
    try:
        if args.mock and args.validate_only:
            parser.error("Choose either --mock or --validate-only. No AWS calls made.")
        if args.journal is not None and args.journal.resolve() == args.output.resolve():
            parser.error("Journal and result paths must be different. No AWS calls made.")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Verify the output directory is writable before any billable operation.
        with tempfile.TemporaryFile(dir=args.output.parent):
            pass
        if args.mock:
            rows = [{"expected": "synthetic", "predicted": "synthetic", "enrolled": True, "similarity": 93,
                     **{key: "synthetic" for key in CONDITIONS}},
                    {"expected": "negative", "predicted": None, "enrolled": False, "similarity": 0,
                     **{key: "synthetic" for key in CONDITIONS}}]
            operations = {}
        elif args.validate_only and args.data_dir:
            validation = validate_dataset(args.data_dir)
            write_json(args.output, {"mode": "validation", "status": "validated", "aws_calls": 0,
                "dataset_validation": validation["summary"],
                "scope": "JPEG files and annotations only; consent, recognition accuracy and application flow are not verified."})
            return 0
        elif args.allow_aws and args.data_dir:
            journal = args.journal or args.output.with_name(args.output.stem + "." + uuid.uuid4().hex + ".journal.json")
            rows, operations = live(args.data_dir, args.profile, args.region, journal_path=journal)
        else:
            parser.error("Use --mock, --validate-only with --data-dir, or both --data-dir and --allow-aws. No AWS calls made.")
        write_json(args.output, report(rows, "mock" if args.mock else "aws", time.monotonic() - started, operations))
    except Exception as exc:
        # Never echo AWS resource names, face IDs, dataset paths or participant identities.
        try:
            write_json(args.output, {"mode": "mock" if args.mock else "validation" if args.validate_only else "aws",
                "status": "incomplete", "error_type": type(exc).__name__, "real_class_validation": "not_measured"})
        except Exception:
            pass  # Preserve the original error when the result location is unwritable.
        parser.exit(1, f"Evaluation incomplete ({type(exc).__name__}); check access/input and temporary collection cleanup.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
