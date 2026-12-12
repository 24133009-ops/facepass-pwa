"""Alternative lab hosting exposes static assets while preserving protected API routes and private storage."""
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from prepare_lab_template import Loader, prepare
import yaml


class LabHostingTests(unittest.TestCase):
    source = Path(__file__).resolve().parents[1] / 'template.yaml'

    def test_default_cloudfront_mode_remains_backward_compatible(self):
        before = self.source.read_bytes()
        implicit = prepare(self.source, 'us-east-1')
        explicit = prepare(self.source, 'us-east-1', 'cloudfront')
        self.assertEqual(implicit, explicit)
        resources = implicit['Resources']
        self.assertEqual(sum(r['Type'] == 'AWS::Serverless::Function' for r in resources.values()), 5)
        self.assertIn('FrontendDistribution', resources)
        self.assertIn('CloudFrontDomain', implicit['Outputs'])
        self.assertNotIn('FrontendOrigin', implicit['Parameters'])
        self.assertEqual(before, self.source.read_bytes())

    def test_api_gateway_mode_keeps_buckets_private_without_cloudfront_dependencies(self):
        before = self.source.read_bytes()
        template = prepare(self.source, 'us-east-1', 'api-gateway')
        resources = template['Resources']
        self.assertNotIn('FrontendDistribution', json.dumps(template))
        self.assertFalse(any('CloudFront' in resource['Type'] for resource in resources.values()))
        self.assertNotIn('DistributionId', template['Outputs'])
        self.assertNotIn('CloudFrontDomain', template['Outputs'])
        self.assertEqual(template['Outputs']['FrontendUrl']['Value'], {
            'Fn::Sub': 'https://${HttpApiGateway}.execute-api.${AWS::Region}.amazonaws.com'})
        for name in ('FrontendAppBucket', 'PhotoStorageBucket'):
            self.assertTrue(all(resources[name]['Properties']['PublicAccessBlockConfiguration'].values()))
        statements = resources['FrontendBucketPolicy']['Properties']['PolicyDocument']['Statement']
        self.assertEqual(len(statements), 1)
        self.assertEqual(statements[0]['Sid'], 'DenyInsecureTransport')
        self.assertEqual(statements[0]['Effect'], 'Deny')
        self.assertEqual(before, self.source.read_bytes())

    def test_only_new_static_routes_disable_jwt(self):
        original = yaml.load(self.source.read_text(encoding='utf-8'), Loader=Loader)
        template = prepare(self.source, 'us-east-1', 'api-gateway')
        resources = template['Resources']
        api_auth = resources['HttpApiGateway']['Properties']['Auth']
        self.assertEqual(api_auth, original['Resources']['HttpApiGateway']['Properties']['Auth'])
        self.assertEqual(api_auth['DefaultAuthorizer'], 'CognitoAuthorizer')
        self.assertEqual(resources['HttpApiGateway']['Properties']['DefaultRouteSettings'],
                         original['Resources']['HttpApiGateway']['Properties']['DefaultRouteSettings'])
        protected = []
        public = []
        functions = []
        for name, resource in resources.items():
            if resource['Type'] != 'AWS::Serverless::Function':
                continue
            props = resource['Properties']
            functions.append(props)
            self.assertEqual(props['Role'], {'Ref': 'ExistingLambdaRoleArn'})
            self.assertNotIn('Policies', props)
            self.assertTrue(Path(props['CodeUri']).is_absolute())
            for event in props.get('Events', {}).values():
                if event['Type'] != 'HttpApi':
                    continue
                route = event['Properties']
                if name == 'StaticFrontendFunction':
                    self.assertEqual(route['Auth'], {'Authorizer': 'NONE'})
                    public.append((route['Method'], route['Path']))
                else:
                    self.assertNotIn('Auth', route)
                    self.assertTrue(route['Path'].startswith('/api/'))
                    protected.append((route['Method'], route['Path']))
        self.assertEqual(len(functions), 6)
        self.assertEqual(len(protected), 15)
        self.assertCountEqual(public, [('GET', '/'), ('HEAD', '/'), ('GET', '/{proxy+}'), ('HEAD', '/{proxy+}')])
        settings = resources['HttpApiGateway']['Properties']['RouteSettings']
        self.assertCountEqual(settings, ['GET /', 'HEAD /', 'GET /{proxy+}', 'HEAD /{proxy+}'])
        self.assertTrue(all(value == {'ThrottlingBurstLimit': 50, 'ThrottlingRateLimit': 25}
                            for value in settings.values()))

    def test_origin_parameter_avoids_api_reference_cycle_and_limits_origins(self):
        template = prepare(self.source, 'us-east-1', 'api-gateway')
        resources = template['Resources']
        expected = {'Ref': 'FrontendOrigin'}
        self.assertEqual(template['Globals']['Function']['Environment']['Variables']['ALLOWED_ORIGIN'], expected)
        self.assertEqual(resources['HttpApiGateway']['Properties']['CorsConfiguration']['AllowOrigins'],
                         [expected])
        for rule in resources['PhotoStorageBucket']['Properties']['CorsConfiguration']['CorsRules']:
            self.assertEqual(rule['AllowedOrigins'], [expected])
        pattern = template['Parameters']['FrontendOrigin']['AllowedPattern']
        for valid in ['http://localhost:5173', 'https://example.com', 'https://sample.execute-api.us-east-1.amazonaws.com']:
            self.assertIsNotNone(re.fullmatch(pattern, valid))
        for invalid in ['http://example.com', 'https://user:pass@example.com', 'https://example.com/api',
                        'https://*.example.com', 'https://example.com/', 'https://example.com?token=x', 'https://a..com']:
            self.assertIsNone(re.fullmatch(pattern, invalid))

    def test_static_function_keeps_original_csp_and_bounded_runtime(self):
        original = yaml.load(self.source.read_text(encoding='utf-8'), Loader=Loader)
        template = prepare(self.source, 'us-east-1', 'api-gateway')
        resources = template['Resources']
        static = resources['StaticFrontendFunction']['Properties']
        self.assertEqual(static['Handler'], 'handlers.static_handler.lambda_handler')
        self.assertEqual((static['Timeout'], static['MemorySize']), (10, 256))
        self.assertEqual(static['Environment']['Variables']['FRONTEND_BUCKET'], {'Ref': 'FrontendAppBucket'})
        csp = original['Resources']['FrontendSecurityHeaders']['Properties']['ResponseHeadersPolicyConfig'][
            'SecurityHeadersConfig']['ContentSecurityPolicy']['ContentSecurityPolicy']
        self.assertEqual(static['Environment']['Variables']['STATIC_CSP'], csp)
        self.assertEqual(resources['StaticFrontendLogGroup']['Properties']['RetentionInDays'],
                         {'Ref': 'LambdaLogRetentionDays'})

    def test_invalid_hosting_mode_is_rejected_without_changing_source(self):
        before = self.source.read_bytes()
        with self.assertRaises(ValueError):
            prepare(self.source, 'us-east-1', 'public-s3')
        self.assertEqual(before, self.source.read_bytes())

    def test_bootstrap_and_public_origin_resolve_without_duplicate_cors_items(self):
        template = prepare(self.source, 'us-east-1', 'api-gateway')
        resources = template['Resources']
        lists = [resources['HttpApiGateway']['Properties']['CorsConfiguration']['AllowOrigins']]
        lists.extend(rule['AllowedOrigins'] for rule in
                     resources['PhotoStorageBucket']['Properties']['CorsConfiguration']['CorsRules'])
        for origin in ('http://localhost:5173', 'https://example.execute-api.us-east-1.amazonaws.com'):
            with self.subTest(origin=origin):
                for values in lists:
                    resolved = [origin if value == {'Ref': 'FrontendOrigin'} else value for value in values]
                    self.assertEqual(len(resolved), len(set(resolved)))
