import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.extend((str(ROOT / "scripts"), str(ROOT / "AIphaD0m/src")))

from aiphad0m import production_verifier as v
from governance_policy import load_policy


def raw(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


class ProductionVerifierTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.key = Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.key_id = hashlib.sha256(public).hexdigest()
        self.now = 1800000000
        self.trust = v.TrustStore(self.root, self.key_id)
        self.write("carbon-ed25519.json", {
            "schema_version": 1, "issuer": "AIphaD0c", "algorithm": "Ed25519",
            "public_key_raw_hex": public.hex(), "key_id_sha256": self.key_id,
            "purpose": "bounded_local_approval", "recovery_test": "challenge_verified",
        })
        self.revocation = {
            "schema_version": 1, "issuer": "AIphaD0c", "key_id": self.key_id,
            "state": "confirmed", "checked_at": self.now - 10, "expires_at": self.now + 600,
            "revoked_key_ids": [], "revoked_payload_sha256": [], "revoked_approval_sha256": [],
        }
        self.update_revocation()
        policy_path = ROOT / ".github/policy/constitution.json"
        policy = load_policy(policy_path)
        self.context = v.ProductionContext("worker-1", v.p.digest(policy_path.read_bytes()),
                                           "b" * 64, "c" * 64, policy["local_production"], self.trust)
        self.plan = {
            "schema_version": 1, "operation": v.OPERATION, "cycle_id": "0" * 32,
            "worker_id": self.context.worker_id, "policy_sha256": self.context.policy_sha256,
            "build_sha256": self.context.build_sha256, "toolchain_sha256": self.context.toolchain_sha256,
            "assets": [
                {"asset_id": "visual", "sha256": "1" * 64, "rights_sha256": "2" * 64},
                {"asset_id": "audio", "sha256": "3" * 64, "rights_sha256": "4" * 64},
            ],
            "output_id": "private-review",
            "parameters": {"width": 320, "height": 180, "frames": 24, "fps": 24},
            "stages": [{"stage": stage, "job_id": str(i + 1) * 32, "timeout_ms": 1000,
                        "scratch_bytes": 2048, "output_bytes": 1024 if i != 2 else 0}
                       for i, stage in enumerate(v.STAGES)],
            "limits": {"timeout_ms": 3000, "scratch_bytes": 6144, "network": "deny",
                       "external_spend": 0, "retries": 0},
        }

    def write(self, name, data):
        path = self.root / name
        path.write_bytes(raw(data))
        path.chmod(0o600)
        return path

    def update_revocation(self, **changes):
        return self.write("production-revocation.json", {**self.revocation, **changes})

    def sign(self, value, kind="production-plan-approval", domain=v.PLAN_DOMAIN,
             key=None, expires=None):
        data = raw(value)
        approval = raw({
            "schema_version": 1, "issuer": "AIphaD0c", "key_id": self.key_id,
            "kind": kind, "job_sha256": v.p.digest(data),
            "issued_at": self.now - 1, "expires_at": expires or self.now + 60,
        })
        return data, approval, (key or self.key).sign(domain + approval)

    def verify(self, bundle=None):
        return v.verify_plan(*(bundle or self.sign(self.plan)), self.context, now=self.now)

    def test_exact_production_plan_signature(self):
        bundle = self.sign(self.plan)
        self.assertEqual(self.verify(bundle).sha256, v.p.digest(bundle[0]))
        for other, reason in [
            (self.sign(self.plan, domain=v.STAGE_DOMAIN), "invalid_signature"),
            (self.sign(self.plan, key=Ed25519PrivateKey.generate()), "invalid_signature"),
            ((bundle[0] + b"\n", *bundle[1:]), "approval_binding_mismatch"),
            (self.sign(dict(self.plan, operation="fixture.production_cycle")), "invalid_production_identity"),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(v.p.ProtocolError, reason):
                self.verify(other)

    def test_production_scope_and_pins(self):
        for field, value, reason in [
            ("toolchain_sha256", "9" * 64, "production_context_mismatch"),
            ("assets", [], "invalid_asset_set"),
            ("assets", self.plan["assets"][:1], "first_production_scope_mismatch"),
            ("parameters", dict(self.plan["parameters"], frames=23), "first_production_scope_mismatch"),
            ("output_id", "elsewhere", "first_production_scope_mismatch"),
            ("parameters", dict(self.plan["parameters"], frames=121), "production_geometry_denied"),
            ("limits", dict(self.plan["limits"], network="allow"), "production_limits_denied"),
        ]:
            with self.subTest(field=field), self.assertRaisesRegex(v.p.ProtocolError, reason):
                self.verify(self.sign(dict(self.plan, **{field: value})))
        duplicate = copy.deepcopy(self.plan)
        duplicate["stages"][1]["job_id"] = duplicate["stages"][0]["job_id"]
        with self.assertRaisesRegex(v.p.ProtocolError, "production_stage_denied"):
            self.verify(self.sign(duplicate))

    def test_revocation_is_live_and_fails_closed(self):
        bundle = self.sign(self.plan)
        self.verify(bundle)
        for changes, reason in [
            ({"state": "unconfirmed"}, "revocation_unconfirmed"),
            ({"expires_at": self.now}, "revocation_not_current"),
            ({"checked_at": self.now + 1}, "revocation_not_current"),
            ({"revoked_key_ids": [self.key_id]}, "carbon_key_revoked"),
            ({"revoked_payload_sha256": [v.p.digest(bundle[0])]}, "approval_revoked"),
            ({"revoked_approval_sha256": [v.p.digest(bundle[1])]}, "approval_revoked"),
        ]:
            self.update_revocation(**changes)
            with self.subTest(reason=reason), self.assertRaisesRegex(v.p.ProtocolError, reason):
                self.verify(bundle)
        path = self.update_revocation()
        path.chmod(0o644)
        with self.assertRaisesRegex(v.p.ProtocolError, "unsafe_trust_record"):
            self.verify(bundle)
        path.unlink()
        with self.assertRaisesRegex(v.p.ProtocolError, "trust_record_unavailable"):
            self.verify(bundle)

    def test_stage_rechecks_plan_and_binds_predecessor_and_deadline(self):
        plan = self.sign(self.plan)
        predecessor = "d" * 64
        stage = {"schema_version": 1, "stage": "E5", "cycle_id": self.plan["cycle_id"],
                 "job_id": self.plan["stages"][1]["job_id"], "plan_sha256": v.p.digest(plan[0]),
                 "predecessor_receipt_sha256": predecessor}
        stage_bundle = self.sign(stage, "production-stage-approval", v.STAGE_DOMAIN)

        def verify_stage(receipt=predecessor, deadline=self.now + 60):
            return v.verify_stage(*stage_bundle, self.context, plan_bundle=plan, expected_stage="E5",
                                  predecessor_receipt_sha256=receipt, cycle_deadline=deadline, now=self.now)

        self.assertEqual(verify_stage(), v.p.digest(stage_bundle[0]))
        with self.assertRaisesRegex(v.p.ProtocolError, "production_stage_binding_mismatch"):
            verify_stage("e" * 64)
        with self.assertRaisesRegex(v.p.ProtocolError, "stage_outside_cycle_window"):
            verify_stage(deadline=self.now + 59)
        self.update_revocation(revoked_approval_sha256=[v.p.digest(plan[1])])
        with self.assertRaisesRegex(v.p.ProtocolError, "approval_revoked"):
            verify_stage()

    def day_grant(self, plans, **changes):
        day = self.context.envelope["f_phase_day_grant"]
        value = {
            "schema_version": 1, "kind": v.DAY_KIND, "issuer": "AIphaD0c",
            "key_id": self.key_id, "worker_id": self.context.worker_id,
            "policy_sha256": self.context.policy_sha256, "build_sha256": self.context.build_sha256,
            "toolchain_sha256": self.context.toolchain_sha256, "issued_at": self.now - 1,
            "expires_at": day["expires_at"], "plan_sha256s": [v.p.digest(plan) for plan in plans],
        }
        value.update(changes)
        document = raw(value)
        return document, self.key.sign(v.DAY_DOMAIN + document)

    def test_one_day_signature_covers_multiple_plans_and_ordered_stages(self):
        day = self.context.envelope["f_phase_day_grant"]
        self.now = day["not_before"] + 7200
        self.update_revocation(checked_at=self.now - 1, expires_at=self.now + 600)
        plan = raw(self.plan)
        other = raw(dict(self.plan, cycle_id="6" * 32))
        document, signature = self.day_grant((plan, other))
        for candidate in (plan, other):
            self.assertEqual(self.verify((candidate, document, signature)).sha256, v.p.digest(candidate))
        for stage_name, spec in zip(v.STAGES, self.plan["stages"]):
            predecessor = None if stage_name == "E4" else "e" * 64
            stage = raw({"schema_version": 1, "stage": stage_name, "cycle_id": self.plan["cycle_id"],
                         "job_id": spec["job_id"], "plan_sha256": v.p.digest(plan),
                         "predecessor_receipt_sha256": predecessor})
            def verify_stage(pinned_receipt=predecessor, deadline=self.now + 3, signed=document):
                return v.verify_stage(stage, signed, signature, self.context,
                    plan_bundle=(plan, document, signature), expected_stage=stage_name,
                    predecessor_receipt_sha256=pinned_receipt, cycle_deadline=deadline, now=self.now)
            self.assertEqual(verify_stage(), v.p.digest(stage))
            with self.assertRaisesRegex(v.p.ProtocolError, "production_stage_binding_mismatch"):
                verify_stage("f" * 64)
            with self.assertRaisesRegex(v.p.ProtocolError, "stage_day_grant_mismatch"):
                verify_stage(signed=document+b" ")
            with self.assertRaisesRegex(v.p.ProtocolError, "stage_outside_cycle_window"):
                verify_stage(deadline=self.now)
            self.update_revocation(checked_at=self.now - 1, expires_at=self.now + 600,
                                   revoked_payload_sha256=[v.p.digest(stage)])
            with self.assertRaisesRegex(v.p.ProtocolError, "approval_revoked"):
                verify_stage()
            self.update_revocation(checked_at=self.now - 1, expires_at=self.now + 600)

    def test_day_grant_rejects_unlisted_plan_and_invalid_cutoff(self):
        day = self.context.envelope["f_phase_day_grant"]
        self.now = day["expires_at"] - 10
        self.update_revocation(checked_at=self.now - 1, expires_at=self.now + 600)
        plan = raw(self.plan)
        other = raw(dict(self.plan, cycle_id="6" * 32))
        document, signature = self.day_grant((plan,))
        with self.assertRaisesRegex(v.p.ProtocolError, "day_grant_plan_not_listed"):
            self.verify((other, document, signature))
        with self.assertRaisesRegex(v.p.ProtocolError, "day_grant_not_current"):
            self.verify((plan, *self.day_grant((plan,), expires_at=day["expires_at"]+1)))
        with self.assertRaisesRegex(v.p.ProtocolError, "day_grant_not_current"):
            self.verify((plan, *self.day_grant((plan,), issued_at=day["not_before"]-1)))
        with self.assertRaisesRegex(v.p.ProtocolError, "invalid_signature"):
            self.verify((plan,document,self.key.sign(v.PLAN_DOMAIN+document)))
        with self.assertRaisesRegex(v.p.ProtocolError, "day_grant_not_current"):
            v.verify_plan(plan, document, signature, self.context, now=day["expires_at"])
        self.update_revocation(checked_at=self.now - 1, expires_at=self.now + 600,
                               revoked_approval_sha256=[v.p.digest(document)])
        with self.assertRaisesRegex(v.p.ProtocolError, "approval_revoked"):
            self.verify((plan,document,signature))

    def test_day_grant_supports_full_manifest_and_rejects_overflow(self):
        day = self.context.envelope["f_phase_day_grant"]
        self.now = day["not_before"] + 7200
        self.update_revocation(checked_at=self.now - 1, expires_at=self.now + 600)
        plan = raw(self.plan)
        entries = [plan] + [raw(dict(self.plan, cycle_id=f"{i:032x}")) for i in range(1, day["max_plans"])]
        signature = self.day_grant(entries)
        self.assertGreater(len(signature[0]), v.p.MAX_APPROVAL_BYTES)
        self.assertEqual(self.verify((plan, *signature)).sha256, v.p.digest(plan))
        entries.append(raw(dict(self.plan, cycle_id="7" * 32)))
        with self.assertRaisesRegex(v.p.ProtocolError, "day_grant_plan_not_listed"):
            self.verify((plan, *self.day_grant(entries)))
