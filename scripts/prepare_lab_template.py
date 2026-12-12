"""Generate a SAM build input using an existing lab role; never modify the canonical template."""
import argparse
from pathlib import Path
import re
import yaml


class Loader(yaml.SafeLoader):
    pass


def intrinsic(loader, tag, node):
    value = (loader.construct_scalar(node) if isinstance(node, yaml.ScalarNode)
             else loader.construct_sequence(node) if isinstance(node, yaml.SequenceNode)
             else loader.construct_mapping(node))
    return {tag if tag in ('Ref', 'Condition') else f'Fn::{tag}': value}


Loader.add_multi_constructor('!', intrinsic)


def api_gateway_hosting(template):
    resources = template['Resources']
    csp = resources['FrontendSecurityHeaders']['Properties']['ResponseHeadersPolicyConfig'][
        'SecurityHeadersConfig']['ContentSecurityPolicy']['ContentSecurityPolicy']
    for name in ('CloudFrontOriginAccessControl', 'FrontendDistribution', 'FrontendSecurityHeaders'):
        del resources[name]
    template['Parameters']['FrontendOrigin'] = {
        'Type': 'String', 'Default': 'http://localhost:5173',
        'AllowedPattern': r'^(?:http://localhost:5173|https://[a-z0-9](?:[a-z0-9-]*[a-z0-9])?'
                          r'(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*)$',
        'Description': 'Public HTTPS frontend origin or localhost development origin; no path or trailing slash.'}
    origin = {'Ref': 'FrontendOrigin'}
    template['Globals']['Function']['Environment']['Variables']['ALLOWED_ORIGIN'] = origin
    resources['HttpApiGateway']['Properties']['CorsConfiguration']['AllowOrigins'] = [
        'http://localhost:5173', origin]
    for rule in resources['PhotoStorageBucket']['Properties']['CorsConfiguration']['CorsRules']:
        rule['AllowedOrigins'] = ['http://localhost:5173', origin]
    policy = resources['FrontendBucketPolicy']['Properties']['PolicyDocument']
    policy['Statement'] = [statement for statement in policy['Statement'] if statement['Effect'] == 'Deny']
    events = {}
    for route, path in (('Root', '/'), ('Asset', '/{proxy+}')):
        for method in ('GET', 'HEAD'):
            events[method.title() + route] = {'Type': 'HttpApi', 'Properties': {
                'ApiId': {'Ref': 'HttpApiGateway'}, 'Path': path, 'Method': method,
                'Auth': {'Authorizer': 'NONE'}}}
    resources['HttpApiGateway']['Properties']['RouteSettings'] = {
        f'{method} {path}': {'ThrottlingBurstLimit': 50, 'ThrottlingRateLimit': 25}
        for method in ('GET', 'HEAD') for path in ('/', '/{proxy+}')}
    resources['StaticFrontendFunction'] = {'Type': 'AWS::Serverless::Function', 'Properties': {
        'FunctionName': {'Fn::Sub': 'facepass-static-${Stage}'}, 'CodeUri': 'src/',
        'Handler': 'handlers.static_handler.lambda_handler', 'Timeout': 10, 'MemorySize': 256,
        'Environment': {'Variables': {'FRONTEND_BUCKET': {'Ref': 'FrontendAppBucket'}, 'STATIC_CSP': csp}},
        'Events': events}}
    resources['StaticFrontendLogGroup'] = {'Type': 'AWS::Logs::LogGroup', 'Properties': {
        'LogGroupName': {'Fn::Sub': '/aws/lambda/facepass-static-${Stage}'},
        'RetentionInDays': {'Ref': 'LambdaLogRetentionDays'}}}
    for name in ('DistributionId', 'CloudFrontDomain'):
        del template['Outputs'][name]
    template['Outputs']['FrontendUrl'] = {
        'Description': 'HTTPS frontend served by HTTP API Gateway and Lambda from the private static bucket',
        'Value': {'Fn::Sub': 'https://${HttpApiGateway}.execute-api.${AWS::Region}.amazonaws.com'}}
    template['Outputs']['FrontendHosting'] = {
        'Description': 'Frontend hosting mode for this generated lab template', 'Value': 'api-gateway'}


def prepare(source, region, hosting='cloudfront'):
    if not re.fullmatch(r'[a-z]{2}(?:-[a-z]+)+-[0-9]', region):
        raise ValueError('Invalid AWS region')
    if hosting not in ('cloudfront', 'api-gateway'):
        raise ValueError('Invalid frontend hosting mode')
    template = yaml.load(source.read_text(encoding='utf-8'), Loader=Loader)
    if hosting == 'api-gateway':
        api_gateway_hosting(template)
    template['Parameters']['ExistingLambdaRoleArn'] = {
        'Type': 'String', 'AllowedPattern': r'arn:[a-z-]+:iam::[0-9]{12}:role/.+',
        'Description': 'Existing execution role provided by this lab; SAM will not create IAM roles.'}
    template['Parameters']['EnableBudget']['Default'] = 'false'
    template['Parameters']['ApiConnectOrigin']['Default'] = f'https://*.execute-api.{region}.amazonaws.com'
    for resource in template['Resources'].values():
        props = resource.get('Properties', {})
        if resource['Type'] == 'AWS::Serverless::Function':
            props['Role'] = {'Ref': 'ExistingLambdaRoleArn'}
            props.pop('Policies', None)
        for field in ('CodeUri', 'ContentUri'):
            if isinstance(props.get(field), str):
                props[field] = (source.parent / props[field]).resolve().as_posix()
    return template


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('backend/template.yaml'))
    parser.add_argument('--output', type=Path, default=Path('backend/.aws-sam/lab-template.yaml'))
    parser.add_argument('--region', required=True)
    parser.add_argument('--hosting', choices=('cloudfront', 'api-gateway'), default='cloudfront')
    args = parser.parse_args()
    target = args.output.resolve()
    allowed = args.source.resolve().parent / '.aws-sam'
    if not target.is_relative_to(allowed):
        parser.error('Generated templates must stay in the ignored backend/.aws-sam directory')
    result = prepare(args.source.resolve(), args.region, args.hosting)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(result, sort_keys=False), encoding='utf-8')
    print(f'Generated Learner Lab template: hosting={args.hosting}; existing role required; budget disabled by default.')


if __name__ == '__main__':
    main()
