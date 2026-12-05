"""E4 synthetic preview tests. No Blender executable is launched by default."""
import ast
import copy
import dataclasses
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "AIphaD0m/src"))
from aiphad0m import blender_preview as b, job_protocol as p
from aiphad0m.fixture_worker import FixtureError, FixtureWorker


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.root.chmod(0o700)
        # A non-runnable byte fixture, never executed; Popen is substituted.
        self.binary = self.root / "binary-fixture"
        self.binary.write_bytes(b"synthetic executable identity only")
        self.binary.chmod(0o700)
        self.key = Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        trust = p.TrustedFixtureContext(
            "fixture-preview-1", b.preview_build_sha256(),
            p.digest((ROOT / ".github/policy/constitution.json").read_bytes()), public)
        self.context = b.TrustedPreviewContext(trust, self.binary, b._binary_digest(self.binary))
        self.now = int(time.time())
        self.job = {
            "schema_version": 1, "job_id": uuid.uuid4().hex,
            "operation": "fixture.render_preview", "worker_id": trust.worker_id,
            "build_sha256": trust.build_sha256, "policy_sha256": trust.policy_sha256,
            "blender_sha256": self.context.blender_sha256, "template_id": b.TEMPLATE_ID,
            "template_sha256": b.scene_sha256(), "input_assets": [],
            "parameters": {"width": 320, "height": 180, "frames": 2, "fps": 24, "device": "CPU"},
            "limits": {"timeout_ms": 4000, "network": "deny", "provider_spend": 0,
                       "retries": 0, "scratch_bytes": b.MAX_SCRATCH, "output_bytes": b.MAX_OUTPUT},
            "output_type": "png_sequence",
        }

    def signed(self, job=None, changes=None, domain=b.DOMAIN, key=None):
        raw = encode(self.job if job is None else job)
        approval = {"schema_version": 1, "kind": "preview-approval", "issuer": "AIphaD0c",
                    "key_id": self.context.trust.key_id, "job_sha256": p.digest(raw),
                    "issued_at": self.now - 1, "expires_at": self.now + 120}
        approval.update(changes or {})
        body = encode(approval)
        return raw, body, (key or self.key).sign(domain + body)

    def verify(self, bundle=None, context=None, now=None):
        return b.verify_preview(*(bundle or self.signed()), context or self.context,
                                now=self.now if now is None else now)

    def run_preview(self, bundle=None):
        return b.run_approved_preview(self.root, *(bundle or self.signed()), self.context)

    def denied(self, bundle=None, context=None, now=None):
        with self.assertRaises(p.ProtocolError):
            self.verify(bundle, context, now)

    def control(self, value):
        with FixtureWorker(self.root) as worker:
            worker.set_fixture_control(value)

    def record(self):
        return json.loads((self.root / ("job-" + self.job["job_id"] + ".json")).read_text())

    def stage(self):
        return self.root / ("render-" + self.job["job_id"])

    def render_double(self, argv, **kwargs):
        self.assertEqual(argv[0], str(self.binary))
        self.assertEqual(argv[1:10], ["--background", "--factory-startup", "--disable-autoexec",
                                      "--offline-mode", "--threads", "2", "--python-exit-code",
                                      "1", "--python"])
        self.assertEqual(argv[11:], ["--", "320", "180", "2"])
        self.assertEqual(Path(argv[10]).read_bytes(), b.SCENE.read_bytes())
        self.assertEqual(kwargs["cwd"], self.stage())
        self.assertFalse(kwargs["shell"])
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(set(kwargs["env"]), {"HOME", "TMPDIR", "XDG_CACHE_HOME", "BLENDER_USER_RESOURCES"})
        for n in (1, 2):
            Image.new("RGB", (320, 180), (n, 20, 40)).save(self.stage() / "frames" / f"frame-{n:04d}.png")
        return SimpleNamespace(poll=lambda: 0, returncode=0)

    def disk(self, free=b.MIN_FREE + 1):
        return mock.patch.object(b.shutil, "disk_usage", return_value=SimpleNamespace(free=free))

    def test_signed_closed_preview(self):
        value = self.verify()
        self.assertEqual((value.width, value.height, value.frames), (320, 180, 2))
        self.assertEqual(value.template_sha256, b.scene_sha256())
        job = copy.deepcopy(self.job)
        job["parameters"].update(width=1280, height=720, frames=120)
        job["limits"]["timeout_ms"] = b.MAX_TIMEOUT_MS
        self.assertEqual(self.verify(self.signed(job, {"expires_at": self.now + 900})).frames, 120)

    def test_signature_domain_and_exact_bytes(self):
        raw, approval, sig = self.signed()
        self.denied((raw + b"\n", approval, sig))
        self.denied((raw, approval + b"\n", sig))
        self.denied(self.signed(domain=p.DOMAIN))
        self.denied(self.signed(key=Ed25519PrivateKey.generate()))
        self.denied((raw, approval, sig[:-1]))
        self.denied(self.signed(changes={"issuer": "AIphaC0d"}))

    def test_context_binding_revocation_and_build(self):
        bundle = self.signed()
        for field in ("worker_id", "policy_sha256", "build_sha256", "blender_sha256",
                      "template_sha256", "template_id"):
            self.denied(self.signed(dict(self.job, **{field: "0" * 64})))
        for trust in (dataclasses.replace(self.context.trust, revoked_key_ids=frozenset({self.context.trust.key_id})),
                      dataclasses.replace(self.context.trust, revoked_job_sha256=frozenset({p.digest(bundle[0])}))):
            self.denied(bundle, dataclasses.replace(self.context, trust=trust))
        with mock.patch.object(b, "preview_build_sha256", return_value="0" * 64):
            self.denied(bundle)

    def test_resource_and_operation_rejection(self):
        for changed in ({"width": 1920}, {"height": 721}, {"frames": 121},
                        {"frames": True}, {"frames": 1.0}, {"fps": 30},
                        {"device": "GPU"}, {"script": "ignored"}):
            job = copy.deepcopy(self.job)
            job["parameters"].update(changed)
            self.denied(self.signed(job))
        for changed in ({"timeout_ms": 600001}, {"timeout_ms": False}, {"scratch_bytes": b.MAX_SCRATCH + 1},
                        {"output_bytes": b.MAX_OUTPUT + 1}, {"scratch_bytes": 1},
                        {"network": "allow"}, {"provider_spend": 1}, {"retries": 1}):
            job = copy.deepcopy(self.job)
            job["limits"].update(changed)
            self.denied(self.signed(job))
        for changed in ({"operation": "fixture.sleep"}, {"input_assets": [{"id": "test"}]},
                        {"path": "/tmp/x"}, {"schema_version": True}, {"output_type": "movie"}):
            self.denied(self.signed(dict(self.job, **changed)))

    def test_approval_window(self):
        for changed in ({"issued_at": self.now + 1}, {"expires_at": self.now + 2},
                        {"expires_at": self.now + 1800}, {"expires_at": True}):
            self.denied(self.signed(changes=changed))
        self.denied(now=self.now + 121)

    def test_scene_source_compiles(self):
        ast.parse(b.SCENE.read_text())
        self.assertNotIn("import subprocess", b.SCENE.read_text())
        self.assertNotIn("open_mainfile", b.SCENE.read_text())

    def test_success_receipt_and_replay_shared_with_e2(self):
        self.control("RUN")
        bundle = self.signed()
        with self.disk(), mock.patch.object(b.subprocess, "Popen", side_effect=self.render_double):
            receipt = self.run_preview(bundle)
            self.assertEqual(receipt["state"], "FIXTURE_COMPLETE")
            self.assertEqual(receipt["preview_receipt"]["frames"], 2)
            self.assertTrue(receipt["preview_receipt"]["quarantined"])
            self.assertEqual(receipt["signed_preview_approval"]["job_sha256"], p.digest(bundle[0]))
            self.assertEqual(receipt, self.record())
            with self.assertRaisesRegex(FixtureError, "job_replay"):
                self.run_preview(bundle)
        with FixtureWorker(self.root) as worker:
            with self.assertRaisesRegex(FixtureError, "job_replay"):
                worker.run_fixture(self.job["job_id"], 20, 1000)

    def test_stop_and_bad_signature_never_launch(self):
        self.control("STOP")
        raw, approval, sig = self.signed()
        with mock.patch.object(b.subprocess, "Popen") as launch:
            with self.assertRaises(p.ProtocolError):
                self.run_preview((raw, approval, sig[:-1]))
            self.assertFalse(self.stage().exists())
            self.assertEqual(self.run_preview()["state"], "BLOCKED")
            launch.assert_not_called()
        self.control("RUN")
        with self.assertRaisesRegex(FixtureError, "job_replay"):
            self.run_preview()

    def test_disk_reserve_and_binary_mismatch_fail_before_launch(self):
        self.control("RUN")
        with self.disk(b.MIN_FREE - 1), mock.patch.object(b.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(FixtureError, "disk_reserve"):
                self.run_preview()
            launch.assert_not_called()
        self.assertEqual(self.record()["state"], "FAILED")
        self.job["job_id"] = uuid.uuid4().hex
        self.binary.write_bytes(b"changed")
        with self.disk(), mock.patch.object(b.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(FixtureError, "blender_digest_mismatch"):
                self.run_preview()
            launch.assert_not_called()

    def test_output_budget_and_unexpected_frames_are_quarantined(self):
        self.control("RUN")
        self.job["limits"]["output_bytes"] = 1
        with self.disk(), mock.patch.object(b.subprocess, "Popen", side_effect=self.render_double):
            with self.assertRaisesRegex(FixtureError, "stage_budget_exceeded"):
                self.run_preview()
        self.assertEqual(self.record()["state"], "FAILED")
        self.assertNotIn("preview_receipt", self.record())
        self.job["job_id"] = uuid.uuid4().hex
        self.job["limits"]["output_bytes"] = b.MAX_OUTPUT

        def missing(*args, **kwargs):
            result = self.render_double(*args, **kwargs)
            (self.stage() / "frames" / "frame-0002.png").unlink()
            return result

        with self.disk(), mock.patch.object(b.subprocess, "Popen", side_effect=missing):
            with self.assertRaisesRegex(FixtureError, "frame_set_mismatch"):
                self.run_preview()
        self.assertNotIn("preview_receipt", self.record())

    def test_corrupt_png_wrong_size_and_symlink(self):
        approved = self.verify()
        stage = self.stage()
        (stage / "frames").mkdir(parents=True)
        for n in (1, 2):
            Image.new("RGB", (320, 180)).save(stage / "frames" / f"frame-{n:04d}.png")
        target = stage / "frames" / "frame-0002.png"
        target.write_bytes(b"not png")
        with self.assertRaisesRegex(FixtureError, "frame_decode_failed"):
            b._frame_receipt(stage, approved)
        Image.new("RGB", (160, 90)).save(target)
        with self.assertRaisesRegex(FixtureError, "frame_format_mismatch"):
            b._frame_receipt(stage, approved)
        target.unlink()
        target.symlink_to(self.binary)
        with self.disk(), self.assertRaisesRegex(FixtureError, "unsafe_stage_entry"):
            b._check_stage(stage, approved)

    def test_timeout_and_stop_terminate_fixed_substitute_child(self):
        self.control("RUN")
        real_popen = subprocess.Popen
        children = []
        launched = threading.Event()

        def launch(argv, **kwargs):
            child = real_popen([sys.executable, "-I", "-S", "-c", "import time;time.sleep(5)"], **kwargs)
            children.append(child)
            launched.set()
            return child

        self.job["limits"]["timeout_ms"] = 150
        with self.disk(), mock.patch.object(b.subprocess, "Popen", side_effect=launch):
            receipt = self.run_preview()
        self.assertEqual(receipt["state"], "FAILED")
        self.assertEqual(receipt["events"][-1]["reason"], "timeout")
        self.assertIsNotNone(children[-1].poll())

        self.job["job_id"] = uuid.uuid4().hex
        self.job["limits"]["timeout_ms"] = 4000
        launched.clear()
        results, errors = [], []

        def execute():
            try:
                results.append(self.run_preview())
            except BaseException as exc:
                errors.append(exc)

        with self.disk(), mock.patch.object(b.subprocess, "Popen", side_effect=launch):
            thread = threading.Thread(target=execute)
            thread.start()
            try:
                self.assertTrue(launched.wait(2))
                self.control("STOP")
            finally:
                thread.join(6)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors)
        self.assertEqual(results[0]["state"], "CANCELLED")
        self.assertEqual(results[0]["events"][-1]["reason"], "stop_during_render")
        self.assertIsNotNone(children[-1].poll())

    @unittest.skipUnless(os.environ.get("AIPHAD0M_E4_MANUAL_SMOKE") == "1",
                         "explicit offline local Blender smoke test only")
    def test_manual_real_blender_smoke(self):
        # Only a trusted local operator supplies these out-of-band values.
        binary = Path(os.environ["AIPHAD0M_E4_BLENDER_PATH"])
        expected = os.environ["AIPHAD0M_E4_BLENDER_SHA256"]
        self.context = dataclasses.replace(self.context, blender_path=binary, blender_sha256=expected)
        self.job["blender_sha256"] = expected
        self.job["parameters"]["frames"] = 1
        self.job["limits"]["timeout_ms"] = 600000
        self.control("RUN")
        receipt = self.run_preview(self.signed(changes={"expires_at": self.now + 900}))
        self.assertEqual(receipt["state"], "FIXTURE_COMPLETE")
        self.assertEqual(receipt["preview_receipt"]["frames"], 1)


if __name__ == "__main__":
    unittest.main()
