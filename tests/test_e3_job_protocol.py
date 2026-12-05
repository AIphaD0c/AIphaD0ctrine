"""E3 synthetic signatures; all private keys are ephemeral test-only values."""
import copy
import dataclasses
import json
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "AIphaD0m/src"))
from aiphad0m import job_protocol as p
from aiphad0m.fixture_worker import FixtureError, FixtureWorker


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


class JobProtocolTests(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.context = p.TrustedFixtureContext(
            "fixture-worker-1", p.fixture_build_sha256(),
            p.digest((ROOT / ".github/policy/constitution.json").read_bytes()),
            public)
        self.now = int(time.time())
        self.job = {
            "schema_version": 1, "job_id": uuid.uuid4().hex,
            "operation": "fixture.sleep", "worker_id": self.context.worker_id,
            "build_sha256": self.context.build_sha256,
            "policy_sha256": self.context.policy_sha256,
            "template_id": p.TEMPLATE_ID, "template_sha256": p.TEMPLATE_SHA256,
            "input_assets": [], "parameters": {"duration_ms": 20},
            "limits": {"timeout_ms": 2000, "network": "deny",
                       "provider_spend": 0, "retries": 0},
            "output_type": "fixture_receipt",
        }

    def signed(self, raw=None, changes=None, key=None):
        raw = encode(self.job) if raw is None else raw
        approval = {
            "schema_version": 1, "kind": "fixture-approval", "issuer": "AIphaD0c",
            "key_id": self.context.key_id, "job_sha256": p.digest(raw),
            "issued_at": self.now - 1, "expires_at": self.now + 120,
        }
        approval.update(changes or {})
        body = encode(approval)
        return raw, body, (key or self.key).sign(p.DOMAIN + body)

    def verify(self, bundle=None, context=None, now=None):
        return p.verify_fixture(*(bundle or self.signed()), context or self.context,
                                now=self.now if now is None else now)

    def assert_denied(self, bundle=None, context=None, now=None):
        with self.assertRaises(p.ProtocolError):
            self.verify(bundle, context, now)

    def test_valid_exact_bytes(self):
        bundle = self.signed()
        verified = self.verify(bundle)
        self.assertEqual(verified.job_id, self.job["job_id"])
        self.assertEqual(verified.job_sha256, p.digest(bundle[0]))
        self.assertEqual(verified.approval_sha256, p.digest(bundle[1]))
        self.assertEqual(verified.owner_key_id, self.context.key_id)
        self.assertEqual(verified.timeout_ms, 2000)

    def test_job_mutation_and_whitespace_rejected(self):
        raw, body, sig = self.signed()
        modified = dict(self.job, parameters={"duration_ms": 21})
        for altered in (encode(modified), raw + b"\n", json.dumps(self.job, indent=2).encode()):
            with self.subTest(altered=altered[:20]):
                self.assert_denied((altered, body, sig))

    def test_approval_mutation_and_whitespace_rejected(self):
        raw, body, sig = self.signed()
        changed = json.loads(body)
        changed["expires_at"] += 1
        self.assert_denied((raw, encode(changed), sig))
        self.assert_denied((raw, body + b"\n", sig))

    def test_invalid_key_signature_and_domain(self):
        raw, body, sig = self.signed()
        other = Ed25519PrivateKey.generate()
        self.assert_denied(self.signed(key=other))
        self.assert_denied((raw, body, self.key.sign(body)))
        self.assert_denied((raw, body, bytes([sig[0] ^ 1]) + sig[1:]))
        self.assert_denied((raw, body, sig[:-1]))
        self.assert_denied((raw, body, sig.hex()))

    def test_context_is_independently_pinned(self):
        for changes in ({"worker_id": "other-worker"}, {"build_sha256": "1" * 64},
                        {"policy_sha256": "2" * 64},
                        {"owner_public_key": Ed25519PrivateKey.generate().public_key().public_bytes(
                            serialization.Encoding.Raw, serialization.PublicFormat.Raw)}):
            with self.subTest(changes=list(changes)):
                self.assert_denied(context=dataclasses.replace(self.context, **changes))

    def test_measured_build_mismatch(self):
        bundle = self.signed()
        with mock.patch.object(p, "fixture_build_sha256", return_value="0" * 64):
            self.assert_denied(bundle)

    def test_revocation_snapshot(self):
        bundle = self.signed()
        self.assert_denied(bundle, dataclasses.replace(
            self.context, revoked_key_ids=frozenset({self.context.key_id})))
        self.assert_denied(bundle, dataclasses.replace(
            self.context, revoked_job_sha256=frozenset({p.digest(bundle[0])})))

    def test_approval_time_window_and_budget(self):
        for changes in ({"issued_at": self.now + 1}, {"expires_at": self.now},
                        {"expires_at": self.now + 1},
                        {"expires_at": self.now + 1800},
                        {"issued_at": True}, {"issued_at": 1.0}, {"expires_at": "later"},
                        {"expires_at": 4102444801}):
            with self.subTest(changes=changes):
                self.assert_denied(self.signed(changes=changes))
        self.assert_denied(now=self.now + 121)
        self.assert_denied(now=self.now - 2)
        self.assert_denied(now=float("nan"))

    def test_unknown_approval_fields_and_self_approval(self):
        for changes in ({"issuer": "AIphaC0d"}, {"kind": "release-approval"},
                        {"key_id": "0" * 64}, {"schema_version": True},
                        {"public_key": "untrusted"}, {"approved": True}):
            with self.subTest(changes=changes):
                self.assert_denied(self.signed(changes=changes))

    def test_only_closed_fixture_operation(self):
        for changes in ({"operation": "render"}, {"operation": "shell"},
                        {"schema_version": True}, {"schema_version": 2},
                        {"output_type": "video"}, {"command": "ignored"},
                        {"path": "/tmp/input"}, {"approved": True},
                        {"template_id": "untrusted"}, {"template_sha256": "0" * 64},
                        {"input_assets": [{"id": "test", "sha256": "0" * 64}]},
                        {"input_assets": {}}, {"parameters": {"duration_ms": True}},
                        {"parameters": {"duration_ms": 5001}},
                        {"parameters": {"duration_ms": 20, "script": "ignored"}}):
            with self.subTest(changes=changes):
                self.assert_denied(self.signed(encode(dict(self.job, **changes))))

    def test_invalid_resource_limits_even_if_signed(self):
        for changes in ({"timeout_ms": False}, {"timeout_ms": 0},
                        {"timeout_ms": 5001}, {"timeout_ms": 1.0},
                        {"network": "allow"}, {"provider_spend": 1},
                        {"provider_spend": False}, {"retries": 1},
                        {"retries": False}, {"memory": 5}):
            altered = copy.deepcopy(self.job)
            altered["limits"].update(changes)
            with self.subTest(changes=changes):
                self.assert_denied(self.signed(encode(altered)))

    def test_duplicate_keys_malformed_and_oversize(self):
        raw = encode(self.job)
        for malformed in (b'{"schema_version":1,' + raw[1:],
                          raw.replace(b'"duration_ms":20', b'"duration_ms":20,"duration_ms":20'),
                          raw.replace(b'"duration_ms":20', b'"duration_ms":NaN'),
                          b"\xff", b"[]", b"{" * 2000, b" " * (p.MAX_JOB_BYTES + 1)):
            with self.subTest(malformed=malformed[:25]):
                self.assert_denied(self.signed(malformed))
        raw, body, _ = self.signed()
        for malformed in (b'{"issuer":"AIphaD0c",' + body[1:],
                          b" " * (p.MAX_APPROVAL_BYTES + 1)):
            self.assert_denied((raw, malformed, self.key.sign(p.DOMAIN + malformed)))

    def test_no_launch_without_valid_signature(self):
        raw, body, sig = self.signed()
        with tempfile.TemporaryDirectory() as root, FixtureWorker(Path(root)) as worker:
            worker.set_fixture_control("RUN")
            with mock.patch("aiphad0m.fixture_worker.subprocess.Popen") as launch:
                with self.assertRaises(p.ProtocolError):
                    p.run_approved_fixture(worker, raw, body, sig[:-1], self.context)
                launch.assert_not_called()
            self.assertFalse(list(Path(root).glob("job-*.json")))

    def test_signed_execution_receipt_and_replay_across_restart(self):
        bundle = self.signed()
        with tempfile.TemporaryDirectory() as root:
            with FixtureWorker(Path(root)) as worker:
                worker.set_fixture_control("RUN")
                receipt = p.run_approved_fixture(worker, *bundle, self.context)
                self.assertEqual(receipt["state"], "FIXTURE_COMPLETE")
                evidence = receipt["signed_fixture_approval"]
                self.assertEqual(evidence["job_sha256"], p.digest(bundle[0]))
                self.assertEqual(evidence["approval_sha256"], p.digest(bundle[1]))
                self.assertEqual(evidence["owner_key_id"], self.context.key_id)
                self.assertEqual(evidence["build_sha256"], self.context.build_sha256)
                self.assertEqual(evidence["policy_sha256"], self.context.policy_sha256)
                self.assertEqual(receipt, json.loads(
                    (Path(root) / ("job-" + self.job["job_id"] + ".json")).read_text()))
            with FixtureWorker(Path(root)) as restarted:
                # A new valid signature and changed bytes cannot reuse the job ID.
                modified = dict(self.job, parameters={"duration_ms": 21})
                for retry in (bundle, self.signed(encode(modified))):
                    with self.assertRaisesRegex(FixtureError, "job_replay"):
                        p.run_approved_fixture(restarted, *retry, self.context)

    def test_signed_approval_does_not_override_stop(self):
        with tempfile.TemporaryDirectory() as root, FixtureWorker(Path(root)) as worker:
            worker.set_fixture_control("STOP")
            bundle = self.signed()
            with mock.patch("aiphad0m.fixture_worker.subprocess.Popen") as launch:
                receipt = p.run_approved_fixture(worker, *bundle, self.context)
                self.assertEqual(receipt["state"], "BLOCKED")
                launch.assert_not_called()
            worker.set_fixture_control("RUN")
            with self.assertRaisesRegex(FixtureError, "job_replay"):
                p.run_approved_fixture(worker, *bundle, self.context)

    def test_approval_rechecked_under_lock(self):
        bundle = self.signed()
        first = self.verify(bundle)
        with tempfile.TemporaryDirectory() as root, FixtureWorker(Path(root)) as worker:
            worker.set_fixture_control("RUN")
            with mock.patch.object(p, "verify_fixture",
                                   side_effect=[first, p.ProtocolError("expired")]):
                with mock.patch("aiphad0m.fixture_worker.subprocess.Popen") as launch:
                    with self.assertRaisesRegex(FixtureError, "fixture_approval_not_current"):
                        p.run_approved_fixture(worker, *bundle, self.context)
                    launch.assert_not_called()

    def test_approval_rechecked_immediately_before_dispatch(self):
        bundle = self.signed()
        first = self.verify(bundle)
        with tempfile.TemporaryDirectory() as root, FixtureWorker(Path(root)) as worker:
            worker.set_fixture_control("RUN")
            with mock.patch.object(p, "verify_fixture",
                                   side_effect=[first, first, p.ProtocolError("expired")]):
                with mock.patch("aiphad0m.fixture_worker.subprocess.Popen") as launch:
                    receipt = p.run_approved_fixture(worker, *bundle, self.context)
                    self.assertEqual(receipt["state"], "CANCELLED")
                    self.assertEqual(receipt["events"][-1]["reason"], "approval_before_dispatch")
                    launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
