"""E5 adversarial tests and opt-in real FFmpeg/FFprobe smoke."""
import copy
import dataclasses
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
import wave
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "AIphaD0m/src"))
from aiphad0m import blender_preview as b, job_protocol as p, media_pipeline as m
from aiphad0m.fixture_worker import FixtureError, FixtureWorker


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.root.chmod(0o700)
        self.ffmpeg = self.root / "ffmpeg-fixture"
        self.ffprobe = self.root / "ffprobe-fixture"
        for path in (self.ffmpeg, self.ffprobe):
            path.write_bytes(path.name.encode())
            path.chmod(0o700)
        self.key = Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        trust = p.TrustedFixtureContext("fixture-media-1", m.media_build_sha256(),
            p.digest((ROOT / ".github/policy/constitution.json").read_bytes()), public)
        self.context = m.TrustedMediaContext(trust, self.ffmpeg, b._binary_digest(self.ffmpeg),
                                            self.ffprobe, b._binary_digest(self.ffprobe))
        self.now = int(time.time())
        self.source_id = uuid.uuid4().hex
        self.source = self.root / ("render-" + self.source_id)
        (self.source / "frames").mkdir(parents=True, mode=0o700)
        for n in range(1, 4):
            Image.new("RGB", (320, 180), (n * 20, 40, 80)).save(
                self.source / "frames" / f"frame-{n:04d}.png")
        preview = SimpleNamespace(frames=3, width=320, height=180)
        receipt = {"job_id": self.source_id, "policy": "E4-preview-v0.1",
                   "state": "FIXTURE_COMPLETE", "exit_code": 0, "events": [],
                   "signed_preview_approval": {"job_sha256": "1" * 64},
                   "preview_receipt": b._frame_receipt(self.source, preview)}
        self.source_name = "job-" + self.source_id + ".json"
        with FixtureWorker(self.root) as worker:
            worker._write(self.source_name, encode(receipt))
        self.job = {
            "schema_version": 1, "job_id": uuid.uuid4().hex,
            "operation": "fixture.assemble_media", "worker_id": trust.worker_id,
            "build_sha256": trust.build_sha256, "policy_sha256": trust.policy_sha256,
            "ffmpeg_sha256": self.context.ffmpeg_sha256, "ffprobe_sha256": self.context.ffprobe_sha256,
            "template_id": m.TEMPLATE_ID, "template_sha256": m.TEMPLATE_SHA256,
            "input_assets": [{"source_job_id": self.source_id, "receipt_sha256": p.digest(encode(receipt)),
                              "manifest_sha256": receipt["preview_receipt"]["manifest_sha256"]}],
            "parameters": {"width": 320, "height": 180, "frames": 3, "fps": 24,
                           "audio": "synthetic_pulse"},
            "limits": {"timeout_ms": 4000, "network": "deny", "provider_spend": 0,
                       "retries": 0, "scratch_bytes": b.MAX_SCRATCH, "output_bytes": b.MAX_OUTPUT},
            "output_type": "prores_fcpxml",
        }

    def signed(self, job=None, changes=None, domain=m.DOMAIN, key=None):
        raw = encode(self.job if job is None else job)
        approval = {"schema_version": 1, "kind": "media-approval", "issuer": "AIphaD0c",
                    "key_id": self.context.trust.key_id, "job_sha256": p.digest(raw),
                    "issued_at": self.now - 1, "expires_at": self.now + 120}
        approval.update(changes or {})
        body = encode(approval)
        return raw, body, (key or self.key).sign(domain + body)

    def verify(self, bundle=None, context=None, now=None):
        return m.verify_media(*(bundle or self.signed()), context or self.context,
                              now=self.now if now is None else now)

    def denied(self, bundle=None, context=None, now=None):
        with self.assertRaises(p.ProtocolError):
            self.verify(bundle, context, now)

    def run_media(self, bundle=None):
        return m.run_approved_media(self.root, *(bundle or self.signed()), self.context)

    def control(self, value):
        with FixtureWorker(self.root) as worker:
            worker.set_fixture_control(value)

    def stage(self):
        return self.root / ("media-" + self.job["job_id"])

    def record(self):
        return json.loads((self.root / ("job-" + self.job["job_id"] + ".json")).read_text())

    def disk(self, free=b.MIN_FREE + 1):
        return mock.patch.object(m.shutil, "disk_usage", return_value=SimpleNamespace(free=free))

    def probe(self):
        return {"streams": [
            {"codec_type": "video", "codec_name": "prores", "profile": "Standard",
             "pix_fmt": "yuv422p10le", "color_space": "bt709", "width": 320, "height": 180,
             "r_frame_rate": "24/1", "avg_frame_rate": "24/1", "nb_read_frames": "3",
             "start_pts": 0, "time_base": "1/12288", "duration_ts": 1536},
            {"codec_type": "audio", "codec_name": "pcm_s16le", "sample_rate": "48000",
             "channels": 2, "start_pts": 0, "time_base": "1/48000", "duration_ts": 6000},
        ]}

    def media_double(self, argv, **kwargs):
        self.assertEqual(kwargs["cwd"], self.stage())
        self.assertFalse(kwargs["shell"])
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(set(kwargs["env"]), {"HOME", "TMPDIR", "XDG_CACHE_HOME", "LC_ALL"})
        if argv[0] == str(self.ffmpeg):
            self.assertEqual(argv, m._encode_command(self.context))
            self.assertEqual(argv.count("-protocol_whitelist"), 2)
            self.assertNotIn("-shortest", argv)
            self.assertEqual(argv[-1], "preview.mov")
            with wave.open(str(self.stage() / "audio.wav"), "rb") as wav:
                self.assertEqual((wav.getframerate(), wav.getnchannels(), wav.getsampwidth(),
                                  wav.getnframes()), (48000, 2, 2, 6000))
            (self.stage() / "preview.mov").write_bytes(b"synthetic movie test double")
        else:
            self.assertEqual(argv, m._probe_command(self.context))
            kwargs["stdout"].write(encode(self.probe()))
            kwargs["stdout"].flush()
        return SimpleNamespace(poll=lambda: 0, returncode=0)

    def test_signed_closed_media(self):
        value = self.verify()
        self.assertEqual((value.width, value.height, value.frames), (320, 180, 3))
        self.assertEqual(value.source_job_id, self.source_id)
        self.assertEqual(value.source_manifest_sha256, self.job["input_assets"][0]["manifest_sha256"])

    def test_domain_signature_and_exact_bytes(self):
        raw, body, sig = self.signed()
        self.denied((raw + b"\n", body, sig))
        self.denied((raw, body + b"\n", sig))
        self.denied(self.signed(domain=p.DOMAIN))
        self.denied(self.signed(domain=b.DOMAIN))
        self.denied(self.signed(key=Ed25519PrivateKey.generate()))
        self.denied((raw, body, sig[:-1]))
        self.denied(self.signed(changes={"issuer": "AIphaC0d"}))

    def test_context_and_revocation(self):
        bundle = self.signed()
        for field in ("worker_id", "policy_sha256", "build_sha256", "ffmpeg_sha256",
                      "ffprobe_sha256", "template_sha256"):
            self.denied(self.signed(dict(self.job, **{field: "0" * 64})))
        for trust in (dataclasses.replace(self.context.trust,
                      revoked_key_ids=frozenset({self.context.trust.key_id})),
                      dataclasses.replace(self.context.trust,
                      revoked_job_sha256=frozenset({p.digest(bundle[0])}))):
            self.denied(bundle, dataclasses.replace(self.context, trust=trust))
        with mock.patch.object(m, "media_build_sha256", return_value="0" * 64):
            self.denied(bundle)

    def test_reject_parameters_assets_and_resource_escalation(self):
        for changed in ({"frames": 121}, {"fps": 30}, {"audio": "external.wav"}, {"width": 1920},
                        {"frames": True}, {"audio_path": "/tmp/x"}, {"command": "ignored"}):
            job = copy.deepcopy(self.job)
            job["parameters"].update(changed)
            self.denied(self.signed(job))
        for changed in ({"timeout_ms": 600001}, {"output_bytes": b.MAX_OUTPUT + 1},
                        {"scratch_bytes": 1}, {"network": "allow"}, {"retries": 1},
                        {"provider_spend": True}):
            job = copy.deepcopy(self.job)
            job["limits"].update(changed)
            self.denied(self.signed(job))
        for changed in ({"input_assets": []}, {"input_assets": [{"path": "/tmp/a"}]},
                        {"input_assets": [dict(self.job["input_assets"][0], source_job_id="../escape")]},
                        {"input_assets": [dict(self.job["input_assets"][0], source_job_id=self.job["job_id"])]},
                        {"operation": "fixture.render_preview"}, {"path": "/tmp/x"}, {"schema_version": True}):
            self.denied(self.signed(dict(self.job, **changed)))

    def test_window(self):
        for changes in ({"issued_at": self.now + 1}, {"expires_at": self.now + 2},
                        {"expires_at": self.now + 1800}, {"expires_at": True}):
            self.denied(self.signed(changes=changes))
        self.denied(now=self.now + 121)

    def test_pcm_exact_samples_and_reproducibility(self):
        a, c = self.root / "a.wav", self.root / "c.wav"
        self.assertEqual(m._synthetic_audio(a, 120), m._synthetic_audio(c, 120))
        with wave.open(str(a), "rb") as wav:
            self.assertEqual((wav.getframerate(), wav.getnchannels(), wav.getsampwidth(),
                              wav.getnframes()), (48000, 2, 2, 240000))
            data = wav.readframes(2000)
            self.assertNotEqual(data[:1920], bytes(1920))
            self.assertEqual(data[1920:], bytes(6080))

    def test_probe_rejects_mismatch_and_rational_time(self):
        value = self.verify()
        self.assertEqual(m.validate_probe(encode(self.probe()), value)["duration"], "1/8")
        for index, changed in ((0, {"nb_read_frames": "2"}), (0, {"profile": "HQ"}),
                               (0, {"duration_ts": 1535}), (0, {"start_pts": 1}), (0, {"color_space": "smpte170m"}),
                               (1, {"duration_ts": 5999}), (1, {"sample_rate": "44100"}),
                               (1, {"channels": True}), (1, {"time_base": "1/0"})):
            doc = self.probe()
            doc["streams"][index].update(changed)
            with self.assertRaises(FixtureError):
                m.validate_probe(encode(doc), value)
        for raw in (b"{}", b'{"streams":[]}', b" " * (m.PROBE_MAX + 1)):
            with self.assertRaises(FixtureError):
                m.validate_probe(raw, value)

    def test_fcpxml_exact_timing_and_local_uri(self):
        movie = self.root / "private & space.mov"
        raw = m.fcpxml_bytes(movie, self.verify())
        root = ET.fromstring(raw)
        self.assertEqual(root.attrib["version"], "1.10")
        self.assertEqual(root.find("./resources/format").attrib["frameDuration"], "1/24s")
        formats = {node.attrib["id"]: node.attrib for node in root.findall("./resources/format")}
        asset = root.find("./resources/asset")
        sequence = root.find("./event/project/sequence")
        self.assertNotEqual(asset.attrib["format"], sequence.attrib["format"])
        project_format = formats[sequence.attrib["format"]]
        self.assertEqual(project_format["colorSpace"], "1-1-1 (Rec. 709)")
        self.assertEqual((project_format["width"], project_format["height"]), ("320", "180"))
        self.assertEqual((sequence.attrib["audioLayout"], sequence.attrib["audioRate"]), ("stereo", "48k"))
        self.assertEqual(root.find("./resources/asset/media-rep").attrib["src"], movie.as_uri())
        self.assertEqual(root.find("./event/project/sequence/spine/asset-clip").attrib["duration"], "1/8s")
        self.assertNotIn(b"http:", raw)

    def test_success_and_cross_stage_replay(self):
        self.control("RUN")
        bundle = self.signed()
        with self.disk(), mock.patch.object(m.subprocess, "Popen", side_effect=self.media_double) as launch:
            result = self.run_media(bundle)
            self.assertEqual(launch.call_count, 2)
            self.assertEqual(result["state"], "FIXTURE_COMPLETE")
            self.assertTrue(result["media_receipt"]["quarantined"])
            self.assertEqual(result["media_receipt"]["metadata"]["audio_samples_per_channel"], 6000)
            self.assertEqual(result["media_receipt"]["movie"]["sha256"],
                             p.digest((self.stage() / "preview.mov").read_bytes()))
            self.assertEqual(result, self.record())
            with self.assertRaisesRegex(FixtureError, "job_replay"):
                self.run_media(bundle)
        with FixtureWorker(self.root) as worker:
            with self.assertRaisesRegex(FixtureError, "job_replay"):
                worker.run_fixture(self.job["job_id"], 20, 1000)

    def test_stop_signature_disk_and_binary_before_launch(self):
        self.control("STOP")
        raw, body, sig = self.signed()
        with mock.patch.object(m.subprocess, "Popen") as launch:
            with self.assertRaises(p.ProtocolError):
                self.run_media((raw, body, sig[:-1]))
            self.assertEqual(self.run_media()["state"], "BLOCKED")
            launch.assert_not_called()
        self.control("RUN")
        self.job["job_id"] = uuid.uuid4().hex
        with self.disk(b.MIN_FREE - 1), mock.patch.object(m.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(FixtureError, "disk_reserve"):
                self.run_media()
            launch.assert_not_called()
        self.job["job_id"] = uuid.uuid4().hex
        self.ffprobe.write_bytes(b"changed")
        with self.disk(), mock.patch.object(m.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(FixtureError, "media_binary_digest_mismatch"):
                self.run_media()
            launch.assert_not_called()

    def test_tampered_receipt_and_source_frame_fail_before_launch(self):
        self.control("RUN")
        path = self.root / self.source_name
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        with self.disk(), mock.patch.object(m.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(FixtureError, "source_receipt_changed"):
                self.run_media()
            launch.assert_not_called()
        path.write_bytes(original)
        self.job["job_id"] = uuid.uuid4().hex
        Image.new("RGB", (320, 180), (1, 2, 3)).save(self.source / "frames/frame-0002.png")
        with self.disk(), mock.patch.object(m.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(FixtureError, "source_manifest_changed"):
                self.run_media()
            launch.assert_not_called()
        self.assertNotIn("media_receipt", self.record())

    def test_incomplete_or_wrong_probe_is_quarantined(self):
        self.control("RUN")

        def bad_probe(argv, **kwargs):
            result = self.media_double(argv, **kwargs)
            if argv[0] == str(self.ffprobe):
                bad = self.probe()
                bad["streams"][1]["duration_ts"] -= 1
                kwargs["stdout"].seek(0)
                kwargs["stdout"].truncate()
                kwargs["stdout"].write(encode(bad))
                kwargs["stdout"].flush()
            return result

        with self.disk(), mock.patch.object(m.subprocess, "Popen", side_effect=bad_probe):
            with self.assertRaisesRegex(FixtureError, "media_stream_mismatch"):
                self.run_media()
        self.assertEqual(self.record()["state"], "FAILED")
        self.assertNotIn("media_receipt", self.record())
        self.assertFalse((self.stage() / "preview.fcpxml").exists())

    def test_output_budget_before_probe(self):
        self.control("RUN")
        self.job["limits"]["output_bytes"] = 1
        with self.disk(), mock.patch.object(m.subprocess, "Popen", side_effect=self.media_double) as launch:
            with self.assertRaisesRegex(FixtureError, "stage_budget_exceeded"):
                self.run_media()
            self.assertEqual(launch.call_count, 1)
        self.assertNotIn("media_receipt", self.record())

    def test_stop_and_timeout_terminate_substitute_child(self):
        self.control("RUN")
        real_popen = subprocess.Popen
        children = []
        launched = threading.Event()

        def launch(argv, **kwargs):
            child = real_popen([sys.executable, "-I", "-S", "-c", "import time;time.sleep(5)"], **kwargs)
            children.append(child)
            launched.set()
            return child

        self.job["limits"]["timeout_ms"] = 600
        with self.disk(), mock.patch.object(m.subprocess, "Popen", side_effect=launch):
            with self.assertRaisesRegex(FixtureError, "timeout"):
                self.run_media()
        self.assertTrue(children)
        self.assertIsNotNone(children[-1].poll())
        self.job["job_id"] = uuid.uuid4().hex
        self.job["limits"]["timeout_ms"] = 4000
        launched.clear()
        results, errors = [], []

        def execute():
            try:
                results.append(self.run_media())
            except BaseException as exc:
                errors.append(exc)

        with self.disk(), mock.patch.object(m.subprocess, "Popen", side_effect=launch):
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
        self.assertIsNotNone(children[-1].poll())

    @unittest.skipUnless(os.environ.get("AIPHAD0M_E5_CI_SMOKE") == "1",
                         "explicit disposable FFmpeg smoke only")
    def test_real_ffmpeg_smoke(self):
        # Trusted CI runner tools, not production pins. No installation or download.
        ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            self.skipTest("runner has no preinstalled FFmpeg/FFprobe")
        ffmpeg, ffprobe = Path(ffmpeg).resolve(), Path(ffprobe).resolve()
        self.context = dataclasses.replace(self.context, ffmpeg_path=ffmpeg, ffprobe_path=ffprobe,
                          ffmpeg_sha256=b._binary_digest(ffmpeg), ffprobe_sha256=b._binary_digest(ffprobe))
        self.job.update(ffmpeg_sha256=self.context.ffmpeg_sha256, ffprobe_sha256=self.context.ffprobe_sha256)
        self.job["limits"]["timeout_ms"] = 30000
        self.control("RUN")
        # Small synthetic CI fixture only: retain a real 100 MiB free-space
        # reserve on disposable runner, not the 50 GiB production design reserve.
        with mock.patch.object(b, "MIN_FREE", 100 * 1024**2):
            result = self.run_media()
        self.assertEqual(result["state"], "FIXTURE_COMPLETE")
        self.assertEqual(result["media_receipt"]["metadata"]["duration"], "1/8")
        self.assertEqual(result["media_receipt"]["metadata"]["audio_samples_per_channel"], 6000)
        self.assertTrue((self.stage() / "preview.mov").is_file())
        self.assertTrue((self.stage() / "preview.fcpxml").is_file())
        # Decode the real MOV audio and compare exact samples with the staged WAV.
        decoded = subprocess.run([str(ffmpeg), "-nostdin", "-v", "error",
            "-protocol_whitelist", "file", "-f", "mov", "-i", "preview.mov",
            "-map", "0:a:0", "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1"],
            cwd=self.stage(), env={"LC_ALL": "C"}, stdin=subprocess.DEVNULL,
            capture_output=True, check=True, timeout=10).stdout
        with wave.open(str(self.stage() / "audio.wav"), "rb") as wav:
            self.assertEqual(decoded, wav.readframes(wav.getnframes()))


if __name__ == "__main__":
    unittest.main()
