"""Serve the packaged Vite build through an HTTP API v2 Lambda integration."""

import base64
from pathlib import Path


DIST = Path(__file__).parent / "dist"
MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}

# Look up a known build artifact instead of opening a client-supplied path.
FILES = {
    "/" + file.relative_to(DIST).as_posix(): file
    for file in DIST.rglob("*")
    if file.is_file() and file.suffix in MIME_TYPES
}


def lambda_handler(event, context):
    path = event["rawPath"]
    file = FILES.get("/index.html" if path == "/" else path)
    if file is None:
        return {"statusCode": 404, "body": "Not found"}

    cache = "public, max-age=31536000, immutable" if path.startswith("/assets/") else "no-cache"
    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": MIME_TYPES[file.suffix],
            "Cache-Control": cache,
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
        },
        "isBase64Encoded": True,
        "body": base64.b64encode(file.read_bytes()).decode("ascii"),
    }
