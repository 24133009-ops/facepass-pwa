"""Opt-in Rekognition experiment. --mock is offline; reports contain aggregate counts only."""
import argparse
from collections import defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
import sys
import time
import uuid

CONDITIONS = ("lighting", "distance", "angle", "glasses", "mask")
LABELS = {"lighting": {"normal", "low", "backlit"}, "distance": {"near", "medium", "far"},
          "angle": {"front", "left", "right", "up", "down"}, "glasses": {"yes", "no"}, "mask": {"yes", "no"}}


def divide(top, bottom):
    return round(top / bottom, 6) if bottom else None


def metrics(observations, threshold):
    tp = fp = fn = negative = false_accept = genuine = false_reject = 0
    for row in observations:
        score = float(row["similarity"])
        if not math.isfinite(score) or not 0 <= score <= 100:
            raise ValueError("Invalid similarity")
        accepted = bool(row.get("predicted")) and score >= threshold
        enrolled = row["enrolled"]
        correct = enrolled and accepted and row["predicted"] == row["expected"]
        tp += int(correct)
        fp += int(accepted and not correct)
        fn += int(enrolled and not correct)
        genuine += int(enrolled)
        negative += int(not enrolled)
        false_accept += int(not enrolled and accepted)
        false_reject += int(enrolled and not accepted)
    return {"TP": tp, "FP": fp, "FN": fn, "precision": divide(tp, tp + fp),
            "recall": divide(tp, tp + fn), "FAR": divide(false_accept, negative),
            "FRR": divide(false_reject, genuine), "negative_samples": negative,
            "genuine_samples": genuine}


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
    return {"mode": mode, "real_class_validation": "not_measured" if mode == "mock" else "operator_must_document_dataset",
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
        observations.append({**{key: row[key] for key in CONDITIONS}, "expected": row["student_id"],
            "enrolled": row["enrolled"], "predicted": prediction.get("student_id"),
            "similarity": prediction.get("similarity", 0)})
    # Unannotated detections accepted as an identity are false positives as well.
    for pi, prediction in enumerate(predictions):
        if pi not in used:
            observations.append({"expected": None, "enrolled": False,
                "predicted": prediction.get("student_id"), "similarity": prediction.get("similarity", 0),
                **{key: "unannotated_detection" for key in CONDITIONS}})
    return observations


def live(root, profile, region):
    import boto3
    from PIL import Image
    import io

    truth = load_ground_truth(root)
    client = boto3.Session(profile_name=profile, region_name=region).client("rekognition")
    collection = f"facepass-eval-{uuid.uuid4().hex}"
    counts = defaultdict(int)
    identity_map = {}
    for row in truth:
        if row["enrolled"]:
            identity_map[row["student_id"]] = hashlib.sha256(row["student_id"].encode()).hexdigest()
    created = False
    try:
        client.create_collection(CollectionId=collection)
        created = True
        for identity, pseudonym in identity_map.items():
            directory = (root / "enrollment" / identity).resolve()
            if not directory.is_relative_to(root.resolve()):
                raise ValueError("Invalid enrollment directory")
            images = sorted(p for p in directory.glob("*") if p.suffix.lower() in (".jpg", ".jpeg"))
            if not 2 <= len(images) <= 3:
                raise ValueError("Each enrolled identity requires 2..3 JPEG samples")
            for path in images:
                image = safe_file(root, path.relative_to(root)).read_bytes()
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
        for photo in sorted({r["photo"] for r in truth}):
            data = safe_file(root, photo).read_bytes()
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
                        Image={"Bytes": buffer.getvalue()}, FaceMatchThreshold=70, MaxFaces=10)
                    counts["SearchFacesByImage"] += 1
                    matches = response.get("FaceMatches", [])
                    best = matches[0] if matches else {}
                    match_id = best.get("Face", {}).get("ExternalImageId")
                    student = next((key for key, value in identity_map.items() if value == match_id), None)
                    predictions.append({"box": face["BoundingBox"], "student_id": student,
                                        "similarity": best.get("Similarity", 0)})
            observations.extend(align([r for r in truth if r["photo"] == photo], predictions))
        return observations, dict(counts)
    finally:
        if created:
            # Failure is intentionally not swallowed: the operator must clean up.
            client.delete_collection(CollectionId=collection)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mock", action="store_true", help="Offline synthetic self-check; no photos or AWS")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--allow-aws", action="store_true", help="Explicitly allow billable calls and a temporary collection")
    parser.add_argument("--profile", default="facepass")
    parser.add_argument("--region", default="ap-southeast-1")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    started = time.monotonic()
    try:
        if args.mock:
            rows = [{"expected": "synthetic", "predicted": "synthetic", "enrolled": True, "similarity": 93,
                     **{key: "synthetic" for key in CONDITIONS}},
                    {"expected": "negative", "predicted": None, "enrolled": False, "similarity": 0,
                     **{key: "synthetic" for key in CONDITIONS}}]
            operations = {}
        elif args.allow_aws and args.data_dir:
            rows, operations = live(args.data_dir, args.profile, args.region)
        else:
            parser.error("Use --mock, or both --data-dir and --allow-aws. No AWS calls made.")
        args.output.write_text(json.dumps(report(rows, "mock" if args.mock else "aws", time.monotonic() - started,
                                                operations), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as exc:
        # Never echo AWS resource names, face IDs, dataset paths or participant identities.
        parser.exit(1, f"Evaluation incomplete ({type(exc).__name__}); check access/input and temporary collection cleanup.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
