import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import governance_policy as gp
from carbon_authority import carbon_dispatch


MANUAL = {
    "GITHUB_REPOSITORY": "AIphaD0c/AIphaD0ctrine", "GITHUB_REPOSITORY_ID": "1202625827",
    "GITHUB_REPOSITORY_OWNER_ID": "273951503", "GITHUB_ACTOR_ID": "273951503",
    "GITHUB_ACTOR": "AIphaD0c", "GITHUB_TRIGGERING_ACTOR": "AIphaD0c",
    "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch",
    "GITHUB_RUN_ATTEMPT": "1",
}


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

    def test_first_local_production_requires_owner_approval(self):
        operation = self.policy["local_production"]["operation"]
        for role in (*gp.CAPABILITIES, "owner"):
            with self.subTest(role=role):
                decision = "owner_approval_required" if role == "local_worker" else "deny"
                self.assertEqual(gp.classify(self.policy, role, operation),
                                 {"decision": decision, "execution_authorized": False})
        self.assertEqual(gp.require_eligible(ROOT, "local_worker", operation),
                         "owner_approval_required")
        self.assertEqual(gp.classify(self.policy, "local_worker", "approve_bounded_local_production"),
                         {"decision": "owner_only", "execution_authorized": False})

    def test_local_production_envelope_rejects_escalation(self):
        for field, value in [
            ("dispatch_enabled", False),
            ("first_run_only", False),
            ("max_stage_output_bytes", 8 * 1024**2 + 1),
            ("stages", ["E4", "E5", "E6", "publish"]),
            ("max_concurrent_cycles", 2),
            ("max_cycle_ms", 720_001),
            ("max_stage_ms", 90_001),
            ("max_cycle_scratch_bytes", 192 * 1024**2 + 1),
            ("network", "allow"),
            ("external_spend", 1),
            ("carbon_stage_approval_required", False),
            ("owner_controlled_stop_required", False),
            ("worker_export_allowed", True),
            ("worker_publication_allowed", True),
        ]:
            with self.subTest(field=field):
                modified = copy.deepcopy(self.policy)
                modified["local_production"][field] = value
                with self.assertRaises(gp.PolicyError):
                    gp.validate_policy(modified)
        modified = copy.deepcopy(self.policy)
        modified["capabilities"]["local_worker"].append(
            modified["local_production"]["operation"])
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

    def test_runtime_gate_rejects_missing_invalid_and_ineligible_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(gp.PolicyError):
                gp.require_eligible(root, "maintenance", "create_bounded_review_issue")
            path = root / ".github/policy/constitution.json"
            path.parent.mkdir(parents=True)
            path.write_text('{"default_decision":"allow"}', encoding="utf-8")
            with self.assertRaises(gp.PolicyError):
                gp.require_eligible(root, "maintenance", "create_bounded_review_issue")
        with self.assertRaises(gp.PolicyError):
            gp.require_eligible(ROOT, "maintenance", "merge_pr")
        self.assertEqual(gp.require_eligible(ROOT, "maintenance", "prepare_apple_link_draft_after_owner_approval"),
                         "owner_approval_required")

    def test_carbon_dispatch_requires_exact_github_context(self):
        self.assertTrue(carbon_dispatch(MANUAL))
        for field in MANUAL:
            with self.subTest(field=field):
                env = MANUAL.copy()
                del env[field]
                self.assertFalse(carbon_dispatch(env))
                env[field] = "different"
                self.assertFalse(carbon_dispatch(env))

    def test_live_inference_keeps_schedule_and_carbon_only(self):
        import propose_maintenance as proposal
        scheduled = dict(MANUAL, GITHUB_EVENT_NAME="schedule", GITHUB_ACTOR="scheduler",
                         GITHUB_ACTOR_ID="123", GITHUB_TRIGGERING_ACTOR="scheduler")
        for env, admitted in [(MANUAL, True), (scheduled, True),
                              (dict(scheduled, GITHUB_RUN_ATTEMPT="2"), False),
                              (dict(MANUAL, GITHUB_ACTOR_ID="364665594"), False),
                              (dict(MANUAL, GITHUB_EVENT_NAME="push"), False)]:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(sys, "argv", ["proposal", "--live"]), \
                    mock.patch.object(proposal, "evaluate", side_effect=SystemExit(42)) as evaluate:
                with self.assertRaises(SystemExit) as stop:
                    proposal.main()
                self.assertEqual(stop.exception.code, 42 if admitted else 1)
                self.assertEqual(evaluate.called, admitted)

    @mock.patch.dict(os.environ, MANUAL, clear=True)
    def test_cli_blocks_privileged_work_when_contract_fails(self):
        import maintenance_loop as loop
        import propose_maintenance as proposal
        with mock.patch.object(gp, "require_eligible", side_effect=gp.PolicyError("blocked")):
            with mock.patch.object(proposal, "evaluate") as evaluate, mock.patch.object(sys, "argv", ["proposal", "--live"]):
                with self.assertRaises(SystemExit):
                    proposal.main()
                evaluate.assert_not_called()
            for mode, target in [("issues", "plan"), ("stage", "stage"), ("publish", "publish")]:
                with self.subTest(mode=mode), mock.patch.object(loop, target) as operation, mock.patch.object(sys, "argv", ["loop", mode]):
                    with self.assertRaises(SystemExit):
                        loop.main()
                    operation.assert_not_called()


if __name__ == "__main__":
    unittest.main()
