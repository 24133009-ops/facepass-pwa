"""Cold-import each handler using real dependencies, dummy credentials and no network."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


IMPORT_SCRIPT = """
import importlib
import inspect
import socket
import sys
import typing
from unittest.mock import patch

with patch.object(socket.socket, 'connect', side_effect=AssertionError('Network is forbidden')), \
     patch.object(socket, 'getaddrinfo', side_effect=AssertionError('Network is forbidden')), \
     patch.object(socket, 'create_connection', side_effect=AssertionError('Network is forbidden')):
    handler = importlib.import_module(sys.argv[1])
    assert callable(handler.lambda_handler), 'Missing Lambda entry point'
    # Python 3.14 defers annotations; explicitly evaluate them to catch missing
    # names that would already fail at module import under Python 3.12.
    for name in (
        'common.auth', 'common.dynamodb', 'common.log_utils', 'common.mailer',
        'common.rekognition', 'common.responses', 'common.validators', sys.argv[1]
    ):
        module = importlib.import_module(name)
        typing.get_type_hints(module)
        for value in vars(module).values():
            if inspect.isfunction(value) and value.__module__ == module.__name__:
                typing.get_type_hints(value)
"""


class TestHandlersImport(unittest.TestCase):
    def check_handler_import(self, module_name):
        env = os.environ.copy()
        env.pop('AWS_PROFILE', None)
        env.pop('AWS_DEFAULT_PROFILE', None)
        env.update({
            'AWS_ACCESS_KEY_ID': 'testing',
            'AWS_SECRET_ACCESS_KEY': 'testing',
            'AWS_SESSION_TOKEN': 'testing',
            'AWS_SECURITY_TOKEN': 'testing',
            'AWS_REGION': 'ap-southeast-1',
            'AWS_DEFAULT_REGION': 'ap-southeast-1',
            'AWS_EC2_METADATA_DISABLED': 'true',
            'AWS_SHARED_CREDENTIALS_FILE': os.devnull,
            'AWS_CONFIG_FILE': os.devnull,
            'PYTHONDONTWRITEBYTECODE': '1',
        })
        source_dir = Path(__file__).resolve().parents[1] / 'src'
        result = subprocess.run(
            [sys.executable, '-B', '-c', IMPORT_SCRIPT, module_name],
            cwd=source_dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_classes_handler_import(self):
        self.check_handler_import('handlers.classes_handler')

    def test_students_handler_import(self):
        self.check_handler_import('handlers.students_handler')

    def test_enrollment_handler_import(self):
        self.check_handler_import('handlers.enrollment_handler')

    def test_attendance_handler_import(self):
        self.check_handler_import('handlers.attendance_handler')

    def test_attendance_photo_handler_import(self):
        self.check_handler_import('handlers.attendance_photo_handler')

    def test_static_handler_import(self):
        self.check_handler_import('handlers.static_handler')


if __name__ == '__main__':
    unittest.main()
