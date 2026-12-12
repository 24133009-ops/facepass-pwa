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


def prepare(source, region):
    if not re.fullmatch(r'[a-z]{2}(?:-[a-z]+)+-[0-9]', region):
        raise ValueError('Invalid AWS region')
    template = yaml.load(source.read_text(encoding='utf-8'), Loader=Loader)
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
    args = parser.parse_args()
    target = args.output.resolve()
    allowed = args.source.resolve().parent / '.aws-sam'
    if not target.is_relative_to(allowed):
        parser.error('Generated templates must stay in the ignored backend/.aws-sam directory')
    result = prepare(args.source.resolve(), args.region)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(result, sort_keys=False), encoding='utf-8')
    print('Generated Learner Lab template: existing role required; budget disabled by default.')


if __name__ == '__main__':
    main()
