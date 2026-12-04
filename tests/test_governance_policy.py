import copy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import governance_policy as gp


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.policy = gp.expected_policy()

    def test_manifest(self):
        self.assertEqual(gp.load_policy(ROOT / ".github/policy/constitution.json"), self.policy)

    def test_denied_automation_operations(self):
        for role in gp.CAPABILITIES:
            for operation in gp.DENIED:
                self.assertEqual(gp.classify(self.policy, role, operation)["decision"], "deny")

    def test_unknown_roles_and_operations(self):
        for role, op in [("owner", "read_public_evidence"), ("silicon", "invented"),
                         ("local_worker", "record_diagnostics"), (None, "read_public_evidence")]:
            self.assertEqual(gp.classify(self.policy, role, op)["decision"], "deny")

    def test_policy_does_not_authorize_execution(self):
        for role, ops in gp.CAPABILITIES.items():
            for op in ops:
                result = gp.classify(self.policy, role, op)
                self.assertFalse(result["execution_authorized"])
                self.assertIn(result["decision"], {"eligible_subject_to_runtime_controls", "owner_approval_required"})

    def test_link_draft_requires_owner(self):
        self.assertEqual(gp.classify(self.policy, "maintenance", "prepare_apple_link_draft_after_owner_approval")["decision"], "owner_approval_required")

    def test_owner_only_is_not_approval(self):
        self.assertEqual(gp.classify(self.policy, "silicon", "approve_policy"),
                         {"decision": "owner_only", "execution_authorized": False})

    def test_budget_and_permission_escalation_denied(self):
        for field, value in [("inference_output_tokens", 2000), ("new_purchase_authority", True),
                             ("automatic_api_retries", 1), ("scheduled_inference_attempts_per_utc_day", True)]:
            modified = copy.deepcopy(self.policy)
            modified["limits"][field] = value
            with self.assertRaises(gp.PolicyError):
                gp.validate_policy(modified)
            self.assertEqual(gp.classify(modified, "silicon", "read_public_evidence")["decision"], "deny")
        modified = copy.deepcopy(self.policy)
        modified["capabilities"]["silicon"].append("merge_pr")
        with self.assertRaises(gp.PolicyError):
            gp.validate_policy(modified)

    def test_duplicate_keys_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policy.json"
            path.write_text('{"schema_version":1,"schema_version":1}')
            with self.assertRaises(gp.PolicyError):
                gp.load_policy(path)

    def test_unknown_policy_fields_and_false_guards_blocked(self):
        for key, value in [("default_decision", "allow"), ("extra", True), ("owner", "silicon")]:
            modified = copy.deepcopy(self.policy)
            modified[key] = value
            with self.assertRaises(gp.PolicyError):
                gp.validate_policy(modified)
        modified = copy.deepcopy(self.policy)
        modified["requirements"]["main_server_rules_required"] = False
        with self.assertRaises(gp.PolicyError):
            gp.validate_policy(modified)


if __name__ == "__main__":
    unittest.main()
