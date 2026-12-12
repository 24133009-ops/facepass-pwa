"""Release probes remain read-only and fail when infrastructure evidence is missing."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import smoke_aws


class TestReleaseChecks(unittest.TestCase):
    def test_rejects_non_https_and_embedded_credentials(self):
        for url in ['http://example.com', 'https://user:secret@example.com', 'https://example.com/api', 'https://example.com/?token=x']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                smoke_aws.origin(url)

    @patch.object(smoke_aws, 'fetch')
    def test_complete_read_only_evidence(self, fetch):
        def response(url):
            if '/api/' in url:
                return 401, {}, b'{}'
            if url.endswith('/_release.json'):
                return 200, {}, json.dumps({'commit': 'release', 'apiUrl': 'https://api.example.com'}).encode()
            if url.endswith('/sw.js'):
                return 200, {'content-type': 'application/javascript'}, b'/* SW */'
            if url.endswith('/manifest.webmanifest'):
                return 200, {'content-type': 'application/manifest+json'}, b'{}'
            return 200, {'content-security-policy': 'default-src self', 'strict-transport-security': 'max-age=31536000',
                         'x-content-type-options': 'nosniff', 'x-frame-options': 'DENY'}, b'<title>FacePass</title>'
        fetch.side_effect = response
        report = smoke_aws.check('https://web.example.com', 'https://api.example.com', 'release')
        self.assertTrue(report['allPassed'])
        self.assertEqual(report['passed'], report['total'])
        self.assertTrue(all(call.args[0].startswith('https://') for call in fetch.call_args_list))
        report = smoke_aws.check('https://web.example.com', 'https://api.example.com', 'wrong-commit')
        self.assertFalse(report['allPassed'])

    @patch.object(smoke_aws, 'fetch', return_value=(200, {'content-type': 'text/html'}, b'<!DOCTYPE html>'))
    def test_spa_fallback_and_open_api_fail_acceptance(self, _fetch):
        report = smoke_aws.check('https://web.example.com', 'https://api.example.com')
        self.assertFalse(report['allPassed'])
        failed = [item['name'] for item in report['checks'] if not item['passed']]
        self.assertIn('/sw.js is not an HTML fallback', failed)
        self.assertIn('JWT required: GET /classes', failed)
