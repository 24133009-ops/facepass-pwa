"""Compare attendance thresholds on labeled, anonymous probes; no AWS calls."""
import argparse
import csv
import math


def read_probes(stream):
    reader = csv.DictReader(stream)
    fields = {"enrolled", "correct_candidate", "similarity"}
    if not fields.issubset(reader.fieldnames or []):
        raise ValueError("Required columns: enrolled,correct_candidate,similarity")
    probes = []
    for row in reader:
        try:
            enrolled, correct = (int(row[key]) for key in ("enrolled", "correct_candidate"))
            raw = row["similarity"].strip()
            score = float(raw) if raw else None
            if enrolled not in (0, 1) or correct not in (0, 1):
                raise ValueError()
            if correct and (not enrolled or score is None):
                raise ValueError()
            if score is not None and not (math.isfinite(score) and 0 <= score <= 100):
                raise ValueError()
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError(f"Invalid probe on CSV line {reader.line_num}") from exc
        probes.append((enrolled, correct, score))
    if not probes:
        raise ValueError("No labeled probes")
    return probes


def evaluate(probes, review, present):
    if not 0 <= review < present <= 100:
        raise ValueError("Expected 0 <= review < present <= 100")
    auto_right = auto_wrong = manual = missed = 0
    for enrolled, correct, score in probes:
        if score is not None and score >= present:
            auto_right += correct
            auto_wrong += 1 - correct
        elif score is not None and score >= review:
            manual += 1
        if enrolled and (not correct or score is None or score < review):
            missed += 1
    return [len(probes), sum(p[0] for p in probes), auto_right, auto_wrong, manual, missed]


if __name__ == "__main__":
    import sys
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_file")
    parser.add_argument("--review", nargs="+", type=float, default=[75, 80, 85])
    parser.add_argument("--present", nargs="+", type=float, default=[90, 95, 99])
    args = parser.parse_args()
    try:
        with open(args.csv_file, encoding="utf-8-sig", newline="") as stream:
            probes = read_probes(stream)
        pairs = [(r, p) for r in args.review for p in args.present]
        rows = [[r, p, *evaluate(probes, r, p)] for r, p in pairs]
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["review", "present", "probes", "enrolled", "auto_correct", "auto_wrong", "manual", "missed_candidate"])
    writer.writerows(rows)
