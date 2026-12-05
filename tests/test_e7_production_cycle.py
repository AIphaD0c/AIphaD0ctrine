"""E7 integration of the actual E4/E5/E6 adapters with synthetic tool doubles."""
import copy
import dataclasses
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "AIphaD0m/src"))
from aiphad0m import blender_preview as b, media_pipeline as m, quality_gate as q
from aiphad0m import job_protocol as p, production_cycle as c
from aiphad0m.fixture_worker import FixtureWorker


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


class ProductionCycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.root.chmod(0o700)
        self.tools = {}
        for name in ("blender", "ffmpeg", "ffprobe"):
            path = self.root / (name + "-fixture")
            path.write_bytes(name.encode())
            path.chmod(0o700)
            self.tools[name] = (path, b._binary_digest(path))
        self.key = Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        policy = p.digest((ROOT / ".github/policy/constitution.json").read_bytes())
        def trust(build):
            return p.TrustedFixtureContext("cycle-fixture-1", build, policy, public)
        self.context = c.TrustedCycleContext(
            b.TrustedPreviewContext(trust(b.preview_build_sha256()), *self.tools["blender"]),
            m.TrustedMediaContext(trust(m.media_build_sha256()), *self.tools["ffmpeg"], *self.tools["ffprobe"]),
            q.TrustedQualityContext(trust(q.quality_build_sha256()), *self.tools["ffmpeg"], *self.tools["ffprobe"]),
            c.cycle_build_sha256())
        self.now = int(time.time())
        mib = 1024**2
        self.plan = {"schema_version": 1, "cycle_id": uuid.uuid4().hex,
                     "operation": "fixture.production_cycle", "worker_id": self.context.trust.worker_id,
                     "policy_sha256": policy, "build_sha256": self.context.build_sha256,
                     "context_sha256": self.context.context_sha256,
                     "parameters": {"width": 320, "height": 180, "frames": 3, "fps": 24},
                     "stages": [{"stage": stage, "job_id": uuid.uuid4().hex,
                                 "timeout_ms": 8000, "scratch_bytes": 100 * mib,
                                 "output_bytes": 50 * mib if stage != "E6" else 0}
                                for stage in c.STAGES],
                     "limits": {"timeout_ms": 120000, "scratch_bytes": 400 * mib,
                                "network": "deny", "provider_spend": 0, "retries": 0}}
        self.bundle = self.sign_plan()
        self.colors = [(70, 80, 90), (100, 110, 120), (130, 140, 150)]
        self.calls = []
        self.control("RUN")

    def sign(self, raw, kind, domain, changes=None, key=None):
        approval = {"schema_version": 1, "kind": kind, "issuer": "AIphaD0c",
                    "key_id": self.context.trust.key_id, "job_sha256": p.digest(raw),
                    "issued_at": self.now - 1, "expires_at": self.now + 240}
        approval.update(changes or {})
        body = encode(approval)
        return raw, body, (key or self.key).sign(domain + body)

    def sign_plan(self, value=None, **kwargs):
        return self.sign(encode(self.plan if value is None else value), "cycle-approval", c.DOMAIN, **kwargs)

    def sign_stage(self, raw, index, **kwargs):
        changes = {"expires_at": self.now + 90}
        changes.update(kwargs.pop("changes", {}))
        return self.sign(raw, ("preview-approval", "media-approval", "quality-approval")[index],
                         (b.DOMAIN, m.DOMAIN, q.DOMAIN)[index], changes=changes, **kwargs)

    def prepare(self, bundle=None):
        return c.prepare_next(self.root, *(bundle or self.bundle), self.context)

    def advance(self, stage_bundle, bundle=None):
        return c.advance(self.root, *(bundle or self.bundle), self.context, *stage_bundle)

    def step(self, index):
        return self.advance(self.sign_stage(self.prepare(), index))

    def control(self, value):
        with FixtureWorker(self.root) as worker:
            worker.set_fixture_control(value)

    def cycle_path(self):
        return self.root / ("cycle-" + self.plan["cycle_id"] + ".json")

    def record(self):
        return json.loads(self.cycle_path().read_bytes())

    def stage_receipt(self, index):
        return self.root / ("job-" + self.plan["stages"][index]["job_id"] + ".json")

    def disk(self):
        return mock.patch.object(c.b.shutil, "disk_usage", return_value=SimpleNamespace(free=b.MIN_FREE + 1))

    def probe(self):
        return {"streams": [
            {"codec_type": "video", "codec_name": "prores", "profile": "Standard",
             "pix_fmt": "yuv422p10le", "color_space": "bt709", "width": 320, "height": 180,
             "r_frame_rate": "24/1", "avg_frame_rate": "24/1", "nb_read_frames": "3",
             "start_pts": 0, "time_base": "1/12288", "duration_ts": 1536},
            {"codec_type": "audio", "codec_name": "pcm_s16le", "sample_rate": "48000",
             "channels": 2, "start_pts": 0, "time_base": "1/48000", "duration_ts": 6000}]}

    def tool_double(self, argv, **kwargs):
        self.assertFalse(kwargs["shell"])
        stage = Path(kwargs["cwd"])
        self.calls.append(stage.name.split("-")[0])
        if argv[0] == str(self.tools["blender"][0]):
            for n, color in enumerate(self.colors, 1):
                Image.new("RGB", (320, 180), color).save(stage / "frames" / f"frame-{n:04d}.png")
        elif argv[0] == str(self.tools["ffprobe"][0]):
            kwargs["stdout"].write(encode(self.probe()))
            kwargs["stdout"].flush()
        elif argv[-1] == "preview.mov":
            (stage / "preview.mov").write_bytes(b"synthetic test movie")
        elif "rawvideo" in argv:
            kwargs["stdout"].write(b"".join(Image.new("RGB", (320, 180), color).tobytes()
                                             for color in self.colors))
            kwargs["stdout"].flush()
        else:
            media_dir = self.root / ("media-" + self.plan["stages"][1]["job_id"])
            with wave.open(str(media_dir / "audio.wav"), "rb") as wav:
                kwargs["stdout"].write(wav.readframes(wav.getnframes()))
            kwargs["stdout"].flush()
        return SimpleNamespace(poll=lambda: 0, returncode=0)

    def test_closed_signed_plan_and_aggregate_limits(self):
        verified = c.verify_cycle(*self.bundle, self.context, now=self.now)
        self.assertEqual(len(verified.stages), 3)
        for field, value in (("schema_version", True), ("operation", "render"),
                             ("context_sha256", "0" * 64), ("path", "/tmp/input")):
            with self.assertRaises(p.ProtocolError):
                c.verify_cycle(*self.sign_plan(dict(self.plan, **{field: value})), self.context)
        for mutation in ("duplicate", "order", "scratch", "time", "output", "network"):
            plan = copy.deepcopy(self.plan)
            if mutation == "duplicate":
                plan["stages"][1]["job_id"] = plan["stages"][0]["job_id"]
            elif mutation == "order":
                plan["stages"].reverse()
            elif mutation == "scratch":
                plan["limits"]["scratch_bytes"] = 1
            elif mutation == "time":
                plan["limits"]["timeout_ms"] = 1
            elif mutation == "output":
                plan["stages"][2]["output_bytes"] = 1
            else:
                plan["limits"]["network"] = "allow"
            with self.subTest(mutation=mutation), self.assertRaises(p.ProtocolError):
                c.verify_cycle(*self.sign_plan(plan), self.context)

    def test_plan_signature_domain_expiry_and_exact_bytes(self):
        raw, body, sig = self.bundle
        for bundle in ((raw + b"\n", body, sig), (raw, body + b"\n", sig),
                       self.sign_plan(key=Ed25519PrivateKey.generate()),
                       self.sign(raw, "cycle-approval", b.DOMAIN),
                       self.sign_plan(changes={"issuer": "AIphaC0d"})):
            with self.assertRaises(p.ProtocolError):
                c.verify_cycle(*bundle, self.context)
        with self.assertRaises(p.ProtocolError):
            c.verify_cycle(*self.bundle, self.context, now=self.now + 241)
        self.assertFalse(self.cycle_path().exists())

    def test_prepare_idempotent_and_stage_signature_required(self):
        with mock.patch.object(subprocess, "Popen") as launch:
            raw = self.prepare()
            first = self.record()
            self.assertEqual(raw, self.prepare())
            self.assertEqual(first["deadline_ms"], self.record()["deadline_ms"])
            self.assertEqual(first["events"], self.record()["events"])
            job, body, sig = self.sign_stage(raw, 0)
            for bundle in ((job, body, sig[:-1]), (job + b"\n", body, sig),
                           self.sign_stage(raw, 0, changes={"expires_at": self.now + 200})):
                with self.assertRaises(p.ProtocolError):
                    self.advance(bundle)
            launch.assert_not_called()
        self.assertEqual(self.record()["state"], "AWAITING_E4")

    def test_full_chain_actual_adapters_and_receipts(self):
        with self.disk(), mock.patch.object(subprocess, "Popen", side_effect=self.tool_double):
            e4 = self.step(0)
            self.assertEqual(e4["state"], "AWAITING_E5", e4)
            e5_job = self.prepare()
            self.assertEqual(json.loads(e5_job)["input_assets"][0]["receipt_sha256"],
                             p.digest(self.stage_receipt(0).read_bytes()))
            e5 = self.advance(self.sign_stage(e5_job, 1))
            self.assertEqual(e5["state"], "AWAITING_E6", e5)
            e6_job = self.prepare()
            self.assertEqual(json.loads(e6_job)["input_assets"][0]["receipt_sha256"],
                             p.digest(self.stage_receipt(1).read_bytes()))
            final = self.advance(self.sign_stage(e6_job, 2))
            self.assertEqual(final["state"], "REVIEW_READY", final)
            self.assertFalse(final["publication_authorized"])
            self.assertTrue(final["result"]["artistic_review_required"])
            self.assertEqual(len(final["completed"]), 3)
            self.assertEqual(final, self.record())
            self.assertEqual(self.calls, ["render", "media", "media", "quality", "quality", "quality"])
            with self.assertRaisesRegex(c.CycleError, "cycle_terminal"):
                self.prepare()

    def test_changed_upstream_receipt_blocks_next_stage(self):
        with self.disk(), mock.patch.object(subprocess, "Popen", side_effect=self.tool_double):
            self.assertEqual(self.step(0)["state"], "AWAITING_E5")
            job = self.prepare()
            path = self.stage_receipt(0)
            path.write_bytes(path.read_bytes() + b"\n")
            result = self.advance(self.sign_stage(job, 1))
        self.assertEqual(result["state"], "QUARANTINED")
        self.assertEqual(self.calls, ["render"])
        self.assertFalse(result["publication_authorized"])

    def test_stop_between_stages_is_terminal(self):
        with self.disk(), mock.patch.object(subprocess, "Popen", side_effect=self.tool_double):
            self.assertEqual(self.step(0)["state"], "AWAITING_E5")
            job = self.prepare()
            self.control("STOP")
            with self.assertRaisesRegex(c.CycleError, "cycle_terminal"):
                self.advance(self.sign_stage(job, 1))
            self.assertEqual(self.record()["state"], "QUARANTINED")
            self.control("RUN")
            with self.assertRaisesRegex(c.CycleError, "cycle_terminal"):
                self.prepare()
        self.assertEqual(self.calls, ["render"])

    def test_stop_run_between_calls_invalidates_old_cycle(self):
        with self.disk(), mock.patch.object(subprocess, "Popen", side_effect=self.tool_double):
            self.assertEqual(self.step(0)["state"], "AWAITING_E5")
            self.control("STOP")
            self.control("RUN")
            with self.assertRaisesRegex(c.CycleError, "cycle_terminal"):
                self.prepare()
        self.assertEqual(self.record()["state"], "QUARANTINED")
        self.assertEqual(self.calls, ["render"])

    def test_warning_requires_carbon_review(self):
        self.colors = [(60, 60, 60), (60, 60, 60), (200, 200, 200)]
        with self.disk(), mock.patch.object(subprocess, "Popen", side_effect=self.tool_double):
            self.assertEqual(self.step(0)["state"], "AWAITING_E5")
            self.assertEqual(self.step(1)["state"], "AWAITING_E6")
            result = self.step(2)
        self.assertEqual(result["state"], "REVIEW_REQUIRED", result)
        self.assertFalse(result["publication_authorized"])

    def test_quality_failure_quarantines_cycle(self):
        self.colors = [(0, 0, 0)] * 3
        with self.disk(), mock.patch.object(subprocess, "Popen", side_effect=self.tool_double):
            self.assertEqual(self.step(0)["state"], "AWAITING_E5")
            self.assertEqual(self.step(1)["state"], "AWAITING_E6")
            result = self.step(2)
        self.assertEqual(result["state"], "QUARANTINED")
        self.assertNotIn("result", result)
        self.assertFalse(result["publication_authorized"])

    def test_stage_failure_never_dispatches_successor(self):
        self.prepare()
        with self.disk(), mock.patch.object(subprocess, "Popen",
                return_value=SimpleNamespace(poll=lambda: 1, returncode=1)) as launch:
            result = self.step(0)
            self.assertEqual(result["state"], "QUARANTINED")
            self.assertEqual(launch.call_count, 1)
            with self.assertRaisesRegex(c.CycleError, "cycle_terminal"):
                self.prepare()

    def test_stop_while_stage_running_terminates_real_child(self):
        job = self.prepare()
        real_popen = subprocess.Popen
        children, results, errors = [], [], []
        launched = threading.Event()
        def launch(argv, **kwargs):
            child = real_popen([sys.executable, "-I", "-S", "-c", "import time;time.sleep(5)"], **kwargs)
            children.append(child)
            launched.set()
            return child
        def execute():
            try:
                results.append(self.advance(self.sign_stage(job, 0)))
            except BaseException as exc:
                errors.append(exc)
        with self.disk(), mock.patch.object(subprocess, "Popen", side_effect=launch):
            thread = threading.Thread(target=execute)
            thread.start()
            try:
                self.assertTrue(launched.wait(2))
                self.control("STOP")
            finally:
                thread.join(6)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors)
        self.assertEqual(results[0]["state"], "QUARANTINED")
        self.assertIsNotNone(children[-1].poll())

    def test_interrupted_cycle_latches_stop_without_replay(self):
        self.prepare()
        record = self.record()
        record["state"] = "IN_FLIGHT"
        self.cycle_path().write_bytes(encode(record))
        with mock.patch.object(subprocess, "Popen") as launch:
            with self.assertRaisesRegex(c.CycleError, "cycle_recovery_required"):
                self.prepare()
            launch.assert_not_called()
        self.assertTrue((self.root / "recovery-required").is_file())
        self.assertEqual((self.root / "control").read_bytes(), b"STOP")
        self.assertEqual(self.record()["state"], "QUARANTINED")

    def test_second_cycle_blocked_while_first_pending(self):
        self.prepare()
        other = copy.deepcopy(self.plan)
        other["cycle_id"] = uuid.uuid4().hex
        for stage in other["stages"]:
            stage["job_id"] = uuid.uuid4().hex
        with self.assertRaisesRegex(c.CycleError, "another_cycle_pending"):
            self.prepare(self.sign_plan(other))

    def test_expired_wall_budget_never_dispatches(self):
        raw = self.prepare()
        record = self.record()
        record["deadline_ms"] = int(time.time() * 1000) - 1
        self.cycle_path().write_bytes(encode(record))
        with mock.patch.object(subprocess, "Popen") as launch:
            with self.assertRaisesRegex(c.CycleError, "cycle_terminal"):
                self.advance(self.sign_stage(raw, 0))
            launch.assert_not_called()
        self.assertEqual(self.record()["state"], "QUARANTINED")


if __name__ == "__main__":
    unittest.main()
