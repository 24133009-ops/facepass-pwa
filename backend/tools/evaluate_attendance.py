"""Offline metrics from pseudonymous, pre-review attendance observations (stdlib only)."""
import argparse
from collections import defaultdict
import csv
import json
import math
from pathlib import Path
import statistics


def ratio(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


def summarize(rows):
    confusion = {truth: {prediction: 0 for prediction in ("present", "absent", "uncertain")}
                 for truth in ("present", "absent")}
    run_latency = {}
    seen = set()
    for row in rows:
        key = row["run_id"], row["student_id"]
        if key in seen:
            raise ValueError("Duplicate student in a run")
        seen.add(key)
        truth, prediction = row["expected_status"], row["predicted_status"]
        if truth not in confusion or prediction not in confusion[truth]:
            raise ValueError("Use present/absent for truth and present/absent/uncertain for prediction")
        confusion[truth][prediction] += 1
        latency = float(row["latency_ms"])
        if not math.isfinite(latency) or latency < 0:
            raise ValueError("Latency must be finite and nonnegative")
        if row["run_id"] in run_latency and run_latency[row["run_id"]] != latency:
            raise ValueError("All students in one run must use the same end-to-end latency")
        run_latency[row["run_id"]] = latency
    total = len(seen)
    present_total = sum(confusion["present"].values())
    absent_total = sum(confusion["absent"].values())
    tp, fp = confusion["present"]["present"], confusion["absent"]["present"]
    tn, fn = confusion["absent"]["absent"], confusion["present"]["absent"]
    uncertain = confusion["present"]["uncertain"] + confusion["absent"]["uncertain"]
    latencies = sorted(run_latency.values())
    return {"observations": total, "runs": len(latencies), "confusion": confusion,
        "present_precision": ratio(tp, tp + fp), "present_recall": ratio(tp, present_total),
        "false_present_rate": ratio(fp, absent_total), "false_absent_rate": ratio(fn, present_total),
        "manual_review_rate": ratio(uncertain, total), "automatic_coverage": ratio(total - uncertain, total),
        "automatic_accuracy": ratio(tp + tn, total - uncertain),
        "latency_ms_median": statistics.median(latencies) if latencies else None,
        "latency_ms_p95": latencies[math.ceil(0.95 * len(latencies)) - 1] if latencies else None}


def evaluate(rows):
    if not rows:
        raise ValueError("No observations supplied")
    groups = defaultdict(list)
    for row in rows:
        if not all(row.get(key, "").strip() for key in (
                "run_id", "student_id", "scenario", "photo_count", "expected_status", "predicted_status", "latency_ms")):
            raise ValueError("Missing required column/value")
        if row["photo_count"] not in ("1", "2", "3", "4"):
            raise ValueError("photo_count must be 1..4")
        groups[(row["scenario"], row["photo_count"])].append(row)
    result = {"overall": summarize(rows), "by_scenario_and_photo_count": []}
    run_settings = {}
    for row in rows:
        settings = row["scenario"], row["photo_count"]
        if row["run_id"] in run_settings and run_settings[row["run_id"]] != settings:
            raise ValueError("A run must have one scenario and photo count")
        run_settings[row["run_id"]] = settings
    for (scenario, photo_count), records in sorted(groups.items()):
        result["by_scenario_and_photo_count"].append({"scenario": scenario,
            "photo_count": int(photo_count), **summarize(records)})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        with args.observations.open(encoding="utf-8-sig", newline="") as source:
            result = evaluate(list(csv.DictReader(source)))
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)


if __name__ == "__main__":
    main()
