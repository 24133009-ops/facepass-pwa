"""Read-only HTTPS acceptance probes; no login, uploads, face recognition or email sending."""
import argparse
import json
from pathlib import Path
import ssl
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def origin(value):
    parsed = urlsplit(value)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path not in ('', '/')):
        raise ValueError('Expected a plain HTTPS origin, without credentials or path')
    return value.rstrip('/')


def fetch(url):
    try:
        with urlopen(Request(url, headers={'User-Agent': 'FacePass-acceptance/1.0'}),
                     context=ssl.create_default_context(), timeout=15) as response:
            return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read(2_000_000)
    except HTTPError as response:
        return response.code, {k.lower(): v for k, v in response.headers.items()}, response.read(8192)


def check(web, api, expected_commit=None):
    web, api = origin(web), origin(api)
    checks = []

    def record(name, passed):
        checks.append({'name': name, 'passed': bool(passed)})

    status, headers, body = fetch(web + '/')
    record('HTTPS frontend renders FacePass', status == 200 and b'facepass' in body.lower())
    record('CSP present', bool(headers.get('content-security-policy')))
    record('HSTS present', bool(headers.get('strict-transport-security')))
    record('nosniff', headers.get('x-content-type-options') == 'nosniff')
    record('frame protection', headers.get('x-frame-options', '').upper() == 'DENY')
    for path, content_type in [('/sw.js', 'javascript'), ('/manifest.webmanifest', 'json')]:
        status, headers, body = fetch(web + path)
        record(path + ' is not an HTML fallback', status == 200 and content_type in headers.get('content-type', '')
               and not body.lstrip().startswith(b'<!DOCTYPE'))
    status, _, body = fetch(web + '/_release.json')
    try:
        release = json.loads(body) if status == 200 else {}
    except ValueError:
        release = {}
    record('release commit matches', bool(release.get('commit')) and
           (not expected_commit or release['commit'] == expected_commit))
    record('release API matches', release.get('apiUrl', '').rstrip('/') == api)
    for path in ['/classes', '/classes/probe', '/classes/probe/students',
                 '/classes/probe/attendance/sessions', '/classes/probe/attendance/probe/result']:
        status, _, _ = fetch(api + '/api' + path)
        record('JWT required: GET ' + path, status == 401)
    return {'checks': checks, 'passed': sum(item['passed'] for item in checks),
            'total': len(checks), 'allPassed': all(item['passed'] for item in checks),
            'scope': 'Unauthenticated read-only probes only; mail, biometric accuracy and owner access are not verified.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--web-url', required=True)
    parser.add_argument('--api-url', required=True)
    parser.add_argument('--expected-commit')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    try:
        report = check(args.web_url, args.api_url, args.expected_commit)
    except (ValueError, URLError, TimeoutError, OSError):
        parser.exit(1, 'Smoke check incomplete: validate HTTPS origins and connectivity.\n')
    serialized = json.dumps(report, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + '\n', encoding='utf-8')
    print(serialized)
    return 0 if report['allPassed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
