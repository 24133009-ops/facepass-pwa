"""Reject accidentally tracked evaluation datasets or private local environment files."""
from pathlib import PurePosixPath
import subprocess
import sys


def forbidden(path):
    name = PurePosixPath(path)
    return (any(part.lower() in {"evaluation-data", "evaluation-results"} for part in name.parts)
            or (name.name.startswith(".env") and name.name.endswith(".local")))


def main():
    paths = subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0")
    rejected = [path for path in paths if path and forbidden(path)]
    if rejected:
        print("Refusing tracked evaluation/private files:", *rejected, sep="\n")
        return 1
    print("No tracked evaluation/private files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
