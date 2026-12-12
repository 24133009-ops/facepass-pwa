"""Serve only public build assets from a private S3 bucket for restricted lab hosting."""
import base64
import os
import re
from urllib.parse import unquote

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from common.log_utils import log_error

FRONTEND_BUCKET = os.environ.get("FRONTEND_BUCKET", "")
STATIC_CSP = os.environ.get("STATIC_CSP", "")
MAX_BODY_BYTES = 4 * 1024 * 1024
s3 = boto3.client("s3", config=Config(connect_timeout=2, read_timeout=4,
    retries={"total_max_attempts": 1}, signature_version="s3v4"))

CONTENT_TYPES = {
    "html": "text/html; charset=utf-8", "js": "application/javascript; charset=utf-8",
    "css": "text/css; charset=utf-8", "svg": "image/svg+xml", "png": "image/png",
    "woff2": "font/woff2", "webmanifest": "application/manifest+json; charset=utf-8",
    "json": "application/json; charset=utf-8",
}
PUBLIC_FILES = frozenset({"index.html", "favicon.svg", "icon-192.png", "icon-512.png",
    "manifest.webmanifest", "registerSW.js", "sw.js", "_release.json"})
HASHED_ASSET = re.compile(r"assets/[A-Za-z0-9_][A-Za-z0-9_.-]{0,160}-[A-Za-z0-9_-]{8,64}\.(?:js|css|woff2|svg|png)")
WORKBOX_ASSET = re.compile(r"workbox-[A-Za-z0-9_-]{8,64}\.js")


def asset_key(raw_path):
    """Decode once and reject ambiguous paths before selecting any S3 object."""
    if (not isinstance(raw_path, str) or not raw_path.startswith("/") or len(raw_path) > 300
            or re.search(r"%(?![0-9a-fA-F]{2})|%2f|%5c", raw_path, re.IGNORECASE)):
        return None
    try:
        path = unquote(raw_path, encoding="utf-8", errors="strict")
    except UnicodeError:
        return None
    if path == "/":
        return "index.html"
    key = path[1:]
    if any(not part or part.startswith(".") for part in key.split("/")):
        return None
    if key in PUBLIC_FILES or HASHED_ASSET.fullmatch(key) or WORKBOX_ASSET.fullmatch(key):
        return key
    return None


def response(status, payload, method, content_type="text/plain; charset=utf-8", immutable=False, length=None):
    policy = STATIC_CSP if STATIC_CSP and "\r" not in STATIC_CSP and "\n" not in STATIC_CSP else "default-src 'none'; frame-ancestors 'none'"
    headers = {
        "Content-Type": content_type, "Content-Security-Policy": policy,
        "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
        "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer", "Permissions-Policy": "camera=(self), microphone=()",
        "Cache-Control": "public, max-age=31536000, immutable" if immutable else "no-store",
    }
    if length is not None:
        headers["Content-Length"] = str(length)
    if status == 405:
        headers["Allow"] = "GET, HEAD"
    return {"statusCode": status, "headers": headers, "isBase64Encoded": True,
            "body": "" if method == "HEAD" else base64.b64encode(payload).decode("ascii")}


def lambda_handler(event, context):
    method = event.get("requestContext", {}).get("http", {}).get("method", "")
    if not FRONTEND_BUCKET or not STATIC_CSP or "\r" in STATIC_CSP or "\n" in STATIC_CSP:
        return response(503, b"Static hosting is not configured.", method)
    if method not in ("GET", "HEAD"):
        return response(405, b"Method not allowed.", method)
    key = asset_key(event.get("rawPath"))
    if key is None:
        return response(404, b"Not found.", method)
    try:
        if method == "HEAD":
            metadata = s3.head_object(Bucket=FRONTEND_BUCKET, Key=key)
            length = metadata["ContentLength"]
            if not isinstance(length, int) or not 0 <= length <= MAX_BODY_BYTES:
                raise ValueError("Static asset exceeds the response limit")
            payload = b""
        else:
            result = s3.get_object(Bucket=FRONTEND_BUCKET, Key=key)
            stream = result["Body"]
            try:
                payload = stream.read(MAX_BODY_BYTES + 1)
                if len(payload) > MAX_BODY_BYTES:
                    raise ValueError("Static asset exceeds the response limit")
            finally:
                stream.close()
            length = len(payload)
        return response(200, payload, method, CONTENT_TYPES[key.rsplit(".", 1)[1]],
            immutable=bool(HASHED_ASSET.fullmatch(key) or WORKBOX_ASSET.fullmatch(key)), length=length)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "NotFound", "404"):
            return response(404, b"Not found.", method)
        log_error("STATIC_STORAGE_ERROR", exc, context)
    except Exception as exc:
        log_error("STATIC_ASSET_ERROR", exc, context)
    return response(502, b"Static asset is temporarily unavailable.", method)
