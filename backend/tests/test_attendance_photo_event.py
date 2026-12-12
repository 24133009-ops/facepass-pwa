"""S3 manifests wait for complete batches and share the HTTP scan/ownership safeguards."""
import hashlib
import io
import json
import unittest
from unittest.mock import Mock, patch
from botocore.exceptions import ClientError
from common import attendance as service
from handlers import attendance_handler as api, attendance_photo_handler as worker


class PhotoEventTests(unittest.TestCase):
    def setUp(self):
        self.db = self.enterContext(patch.object(worker, 'db'))
        self.s3 = self.enterContext(patch.object(worker, 's3'))
        self.scan = self.enterContext(patch.object(worker.service, 'scan'))
        self.enterContext(patch.object(worker, 'PHOTO_BUCKET', 'photos'))
        self.body = {'classId': 'class-one', 'teacherId': 'teacher', 'sessionId': 'upload',
                     's3Keys': [f'attendance/teacher/class-one/upload/{i}.jpg' for i in range(3)]}
        self.key = 'scan-jobs/teacher/class-one/upload.json'
        self.manifest = hashlib.sha256(json.dumps(sorted(self.body['s3Keys'])).encode()).hexdigest()
        self.db.get_session.return_value = {'status': 'queued', 'teacherId': 'teacher', 'manifest': self.manifest}
        self.db.get_class.return_value = {'teacherId': 'teacher', 'collectionId': 'faces'}
        self.s3.get_object.return_value = {'Body': io.BytesIO(json.dumps(self.body).encode())}
        self.ctx = Mock(aws_request_id='run')
        self.ctx.get_remaining_time_in_millis.return_value = 90000
        self.record = {'eventSource': 'aws:s3', 'eventName': 'ObjectCreated:Put',
                       's3': {'bucket': {'name': 'photos'}, 'object': {'key': self.key, 'eTag': 'abcd'}}}

    def deliver(self):
        worker.lambda_handler({'Records': [self.record]}, self.ctx)

    def test_upload_to_review_and_duplicate_delivery(self):
        self.deliver()
        self.s3.get_object.assert_called_once_with(Bucket='photos', Key=self.key, IfMatch='"abcd"')
        self.assertEqual(self.scan.call_args.args[0]['s3Keys'], self.body['s3Keys'])
        self.assertEqual(len(self.scan.call_args.args[0]['s3Keys']), 3)
        self.s3.delete_object.assert_called_once_with(Bucket='photos', Key=self.key)
        self.db.get_session.return_value = {'status': 'draft'}
        self.deliver()
        self.scan.assert_called_once()

    def test_non_attendance_upload_is_ignored(self):
        for key in ['enrollments/teacher/class/student.jpg', 'attendance/teacher/class/upload/0.jpg']:
            self.record['s3']['object']['key'] = key
            self.deliver()
        self.scan.assert_not_called()
        self.s3.get_object.assert_not_called()

    def test_wrong_class_owner_cannot_run_recognition(self):
        self.db.get_class.return_value['teacherId'] = 'another-teacher'
        self.deliver()
        self.scan.assert_not_called()
        self.s3.get_object.assert_not_called()

    def test_transient_failure_retries_and_terminal_failure_is_visible(self):
        self.s3.get_object.side_effect = ClientError({'Error': {'Code': 'SlowDown'}}, 'GetObject')
        with self.assertRaises(RuntimeError):
            self.deliver()
        self.scan.assert_not_called()
        event = {'rawPath': '/api/classes/class-one/attendance/session/result',
                 'requestContext': {'http': {'method': 'GET'}},
                 'pathParameters': {'classId': 'class-one', 'sessionId': 'session'}}
        with patch.object(api, 'verify_class_ownership', return_value=(True, {})), patch.object(api.db, 'get_session') as get:
            for state, expected in [('queued', 202), ('scanning', 202), ('scan_failed', 422)]:
                get.return_value = {'status': state}
                response = api.lambda_handler(event, None)
                self.assertEqual(response['statusCode'], expected)
                self.assertNotIn('absent', json.loads(response['body']))
            get.return_value = None
            self.assertEqual(api.lambda_handler(event, None)['statusCode'], 404)

    def test_enqueue_publishes_complete_batch_without_reading_photos(self):
        body = {k: v for k, v in self.body.items() if k in ('sessionId', 's3Keys')}
        with patch.object(service, 'db') as db:
            db.queue_scan.return_value = True
            result, status = service.enqueue_scan(body, 'class-one', {}, 'teacher',
                'attendance/teacher/class-one/', self.s3, 'photos')
            self.assertEqual(status, 202)
            self.assertEqual(result['sessionId'], service.scoped_session_id('class-one', 'upload'))
            self.assertEqual(json.loads(self.s3.put_object.call_args.kwargs['Body'])['s3Keys'], body['s3Keys'])
            self.s3.get_object.assert_not_called()

    def test_lab_template_reuses_existing_role_and_keeps_source_immutable(self):
        from pathlib import Path
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
        from prepare_lab_template import prepare
        source = Path(__file__).resolve().parents[1] / 'template.yaml'
        before = source.read_bytes()
        template = prepare(source, 'us-east-1')
        functions = [r['Properties'] for r in template['Resources'].values() if r['Type'] == 'AWS::Serverless::Function']
        self.assertEqual(len(functions), 5)
        self.assertTrue(all(p['Role'] == {'Ref': 'ExistingLambdaRoleArn'} and 'Policies' not in p for p in functions))
        self.assertEqual(template['Parameters']['EnableBudget']['Default'], 'false')
        self.assertEqual(before, source.read_bytes())
