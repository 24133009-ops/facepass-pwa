"""Lab hosting exposes only built public assets and never falls back to HTML for missing files."""
import base64
import io
import unittest
from unittest.mock import Mock, patch
from botocore.exceptions import ClientError
from handlers import static_handler as handler


class StaticHandlerTests(unittest.TestCase):
    def setUp(self):
        self.storage = self.enterContext(patch.object(handler, "s3"))
        self.enterContext(patch.object(handler, "FRONTEND_BUCKET", "static-test-bucket"))
        self.enterContext(patch.object(handler, "STATIC_CSP", "default-src 'self'; frame-ancestors 'none'"))
        self.log = self.enterContext(patch.object(handler, "log_error"))

    def invoke(self, path="/", method="GET"):
        return handler.lambda_handler({"rawPath": path, "requestContext": {"http": {"method": method}}}, None)

    def body(self, payload, content_type="application/x-untrusted"):
        stream = io.BytesIO(payload)
        self.storage.get_object.return_value = {"Body": stream, "ContentType": content_type}
        return stream

    def test_root_serves_index_from_only_frontend_bucket_with_server_mime(self):
        stream = self.body("<title>FacePass — điểm danh</title>".encode())
        result = self.invoke()
        self.assertEqual(result["statusCode"], 200)
        self.assertTrue(result["isBase64Encoded"])
        self.assertIn("điểm danh", base64.b64decode(result["body"]).decode())
        self.assertEqual(result["headers"]["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(result["headers"]["Cache-Control"], "no-store")
        self.storage.get_object.assert_called_once_with(Bucket="static-test-bucket", Key="index.html")
        self.assertTrue(stream.closed)

    def test_binary_hashed_asset_and_head_without_reading_body(self):
        payload = b"\x00\xff\x89binary\x80"
        self.body(payload)
        path = "/assets/icon-Abc012_-.png"
        result = self.invoke(path)
        self.assertEqual(base64.b64decode(result["body"]), payload)
        self.assertEqual(result["headers"]["Content-Type"], "image/png")
        self.assertIn("immutable", result["headers"]["Cache-Control"])
        self.storage.reset_mock()
        self.storage.head_object.return_value = {"ContentLength": len(payload)}
        result = self.invoke(path, "HEAD")
        self.assertEqual(result["statusCode"], 200)
        self.assertEqual(result["body"], "")
        self.assertEqual(result["headers"]["Content-Length"], str(len(payload)))
        self.storage.get_object.assert_not_called()
        self.storage.head_object.assert_called_once_with(Bucket="static-test-bucket", Key=path[1:])

    def test_pwa_metadata_never_immutable_and_all_responses_have_security_headers(self):
        for path in ("/index.html", "/sw.js", "/registerSW.js", "/manifest.webmanifest", "/_release.json"):
            with self.subTest(path=path):
                self.body(b"public bytes")
                result = self.invoke(path)
                self.assertEqual(result["statusCode"], 200)
                self.assertEqual(result["headers"]["Cache-Control"], "no-store")
                self.assertEqual(result["headers"]["Content-Security-Policy"], handler.STATIC_CSP)
                self.assertEqual(result["headers"]["X-Frame-Options"], "DENY")
                self.assertEqual(result["headers"]["X-Content-Type-Options"], "nosniff")
                self.assertIn("31536000", result["headers"]["Strict-Transport-Security"])
                self.assertEqual(result["headers"]["Referrer-Policy"], "no-referrer")
                self.assertEqual(result["headers"]["Permissions-Policy"], "camera=(self), microphone=()")
        self.body(b"workbox code")
        self.assertIn("immutable", self.invoke("/workbox-abeb32eb.js")["headers"]["Cache-Control"])

    def test_unknown_and_ambiguous_paths_never_reach_storage(self):
        paths = ["/api", "/api/classes", "/api/classes/../index.html", "/.env", "/assets/.env.js",
                 "/assets/../index.html", "/%2e%2e/index.html", "/assets%2findex-Abc01234.js",
                 "/assets%5cindex-Abc01234.js", "/assets/%252e%252e/index.html", "/%FF", "/%G0",
                 "/assets/unhashed.js", "/assets/index-Abc01234.js.map", "//index.html", "/classes"]
        for path in paths:
            with self.subTest(path=path):
                result = self.invoke(path)
                self.assertEqual(result["statusCode"], 404)
                self.assertEqual(result["headers"]["Cache-Control"], "no-store")
                self.assertEqual(result["headers"]["X-Frame-Options"], "DENY")
        self.storage.get_object.assert_not_called()
        self.storage.head_object.assert_not_called()

    def test_non_read_methods_are_rejected(self):
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", ""):
            with self.subTest(method=method):
                result = self.invoke("/", method)
                self.assertEqual(result["statusCode"], 405)
                self.assertEqual(result["headers"]["Allow"], "GET, HEAD")
        self.storage.get_object.assert_not_called()

    def test_missing_sw_is_actual_404_without_index_fallback(self):
        self.storage.get_object.side_effect = ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        result = self.invoke("/sw.js")
        self.assertEqual(result["statusCode"], 404)
        self.assertNotIn(b"html", base64.b64decode(result["body"]))
        self.storage.get_object.assert_called_once_with(Bucket="static-test-bucket", Key="sw.js")
        self.log.assert_not_called()

    def test_access_denied_and_network_errors_are_safe_502(self):
        for exception in (ClientError({"Error": {"Code": "AccessDenied", "Message": "private information"}}, "GetObject"),
                          TimeoutError("private information")):
            with self.subTest(exception=type(exception).__name__):
                self.storage.get_object.side_effect = exception
                result = self.invoke()
                self.assertEqual(result["statusCode"], 502)
                self.assertNotIn(b"private information", base64.b64decode(result["body"]))
                self.assertEqual(result["headers"]["Cache-Control"], "no-store")

    def test_size_limit_and_read_failure_always_close_stream(self):
        stream = self.body(b"123456789")
        with patch.object(handler, "MAX_BODY_BYTES", 8):
            self.assertEqual(self.invoke()["statusCode"], 502)
        self.assertTrue(stream.closed)
        stream = Mock()
        stream.read.side_effect = OSError("private storage details")
        self.storage.get_object.return_value = {"Body": stream}
        self.assertEqual(self.invoke()["statusCode"], 502)
        stream.read.assert_called_once_with(handler.MAX_BODY_BYTES + 1)
        stream.close.assert_called_once()
        self.storage.head_object.return_value = {"ContentLength": handler.MAX_BODY_BYTES + 1}
        self.assertEqual(self.invoke("/", "HEAD")["statusCode"], 502)

    def test_missing_configuration_fails_closed(self):
        for policy in ("", "default-src 'self'\r\nInvalid: header"):
            with self.subTest(policy=policy), patch.object(handler, "STATIC_CSP", policy):
                result = self.invoke()
                self.assertEqual(result["statusCode"], 503)
                self.assertIn("default-src 'none'", result["headers"]["Content-Security-Policy"])
        with patch.object(handler, "FRONTEND_BUCKET", ""):
            self.assertEqual(self.invoke()["statusCode"], 503)
        self.storage.get_object.assert_not_called()
