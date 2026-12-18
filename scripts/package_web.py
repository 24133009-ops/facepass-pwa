"""Build the AWS frontend and package it with the static Lambda handler."""

import hashlib
import shutil
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
BUILD = ROOT / "build"


def main():
    subprocess.run(
        [shutil.which("npm") or "npm", "run", "build", "--", "--mode", "aws"],
        cwd=FRONTEND,
        check=True,
    )
    BUILD.mkdir(exist_ok=True)
    archive = BUILD / "web.zip"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.write(ROOT / "backend/web/handler.py", "handler.py")
        for file in sorted((FRONTEND / "dist").rglob("*")):
            if file.is_file():
                bundle.write(file, file.relative_to(FRONTEND).as_posix())

    # A new object key makes CloudFormation pick up changes on redeploy.
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()[:16]
    package = archive.replace(BUILD / f"facepass-web-{digest}.zip")
    print(package)


if __name__ == "__main__":
    main()
