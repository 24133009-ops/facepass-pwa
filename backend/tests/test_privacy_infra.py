import time
from pathlib import Path
import unittest
from unittest.mock import patch
import yaml
from common import dynamodb as db


class CloudFormationLoader(yaml.SafeLoader):
    pass


def intrinsic(loader, tag, node):
    return {tag: loader.construct_scalar(node) if isinstance(node, yaml.ScalarNode)
            else loader.construct_sequence(node) if isinstance(node, yaml.SequenceNode) else loader.construct_mapping(node)}


CloudFormationLoader.add_multi_constructor("!", intrinsic)


class TestPrivacyInfra(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = yaml.load((Path(__file__).resolve().parents[1] / "template.yaml").read_text(), Loader=CloudFormationLoader)
        cls.resources = cls.template["Resources"]

    def test_buckets_block_public_access_and_reject_http(self):
        for name, policy in (("PhotoStorageBucket", "PhotoBucketPolicy"), ("FrontendAppBucket", "FrontendBucketPolicy")):
            props = self.resources[name]["Properties"]
            self.assertTrue(all(props["PublicAccessBlockConfiguration"].values()))
            self.assertIn("BucketEncryption", props)
            statements = self.resources[policy]["Properties"]["PolicyDocument"]["Statement"]
            self.assertTrue(any(s["Effect"] == "Deny" and s.get("Condition", {}).get("Bool", {}).get("aws:SecureTransport") is False for s in statements))

    def test_all_lambda_log_groups_have_retention(self):
        logs = [r for r in self.resources.values() if r["Type"] == "AWS::Logs::LogGroup"]
        self.assertEqual(len(logs), 5)
        self.assertTrue(all("RetentionInDays" in resource["Properties"] for resource in logs))

    def test_csp_blocks_scripts_and_frames_but_allows_pwa_requirements(self):
        props = self.resources["FrontendSecurityHeaders"]["Properties"]["ResponseHeadersPolicyConfig"]["SecurityHeadersConfig"]
        csp = props["ContentSecurityPolicy"]["ContentSecurityPolicy"]["Sub"]
        self.assertIn("script-src 'self';", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("img-src 'self' data: blob:", csp)
        self.assertIn("worker-src 'self'", csp)
        self.assertNotIn("https://*;", csp)
        self.assertNotIn("${HttpApiGateway}", csp)  # Avoid API/function/distribution dependency cycle.
        self.assertNotIn("${PhotoStorageBucket}", csp)  # Bucket CORS refers back to distribution.

    @patch("common.dynamodb.sessions_tbl")
    def test_temporary_sessions_expire_but_confirming_records_remove_ttl(self, table):
        db.claim_scan("c", "s", "manifest")
        self.assertGreater(table.put_item.call_args.kwargs["Item"]["expiresAt"], int(time.time()))
        db.claim_confirmation("c", "s", "digest")
        request = table.update_item.call_args.kwargs
        self.assertIn("REMOVE expiresAt", request["UpdateExpression"])
        self.assertIn("expiresAt > :epoch", request["ConditionExpression"])

    @patch("common.dynamodb.sessions_tbl")
    def test_expired_items_not_returned_while_ttl_deletion_pending(self, table):
        table.get_item.return_value = {"Item": {"expiresAt": 1}}
        self.assertIsNone(db.get_session("c", "s"))
        table.query.return_value = {"Items": [{"expiresAt": 1}, {"sessionId": "confirmed"}]}
        self.assertEqual(db.get_sessions_by_class("c"), [{"sessionId": "confirmed"}])
