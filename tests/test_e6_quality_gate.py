"""E6 regression tests: trusted synthetic fixtures, no production media."""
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
from aiphad0m import blender_preview as b, job_protocol as p, media_pipeline as m, quality_gate as q
from aiphad0m.fixture_worker import FixtureError, FixtureWorker


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


class QualityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.root.chmod(0o700)
        self.ffmpeg, self.ffprobe = self.root / "ffmpeg-fixture", self.root / "ffprobe-fixture"
        for path in (self.ffmpeg, self.ffprobe):
            path.write_bytes(path.name.encode())
            path.chmod(0o700)
        self.key = Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        trust = p.TrustedFixtureContext("fixture-quality-1", q.quality_build_sha256(),
            p.digest((ROOT / ".github/policy/constitution.json").read_bytes()), public)
        self.context = q.TrustedQualityContext(trust, self.ffmpeg, b._binary_digest(self.ffmpeg),
                                                self.ffprobe, b._binary_digest(self.ffprobe))
        self.now = int(time.time())
        self.source_id, self.media_id = uuid.uuid4().hex, uuid.uuid4().hex
        self.source = self.root / ("render-" + self.source_id)
        self.media = self.root / ("media-" + self.media_id)
        self.geometry = SimpleNamespace(width=320, height=180, frames=3)
        (self.source / "frames").mkdir(parents=True, mode=0o700)
        (self.media / "frames").mkdir(parents=True, mode=0o700)
        self.write_frames([(70, 80, 90), (100, 110, 120), (130, 140, 150)])
        self.movie = self.media / "preview.mov"
        self.movie.write_bytes(b"synthetic movie test double")
        self.job = {
            "schema_version": 1, "job_id": uuid.uuid4().hex,
            "operation": "fixture.inspect_quality", "worker_id": trust.worker_id,
            "build_sha256": trust.build_sha256, "policy_sha256": trust.policy_sha256,
            "ffmpeg_sha256": self.context.ffmpeg_sha256, "ffprobe_sha256": self.context.ffprobe_sha256,
            "template_id": q.TEMPLATE_ID, "template_sha256": q.TEMPLATE_SHA256,
            "input_assets": [{"media_job_id": self.media_id, "receipt_sha256": "0" * 64}],
            "parameters": {"width": 320, "height": 180, "frames": 3, "fps": 24},
            "limits": {"timeout_ms": 4000, "network": "deny", "provider_spend": 0,
                       "retries": 0, "scratch_bytes": q.MAX_SCRATCH},
            "output_type": "quality_report",
        }
        m._synthetic_audio(self.media / "audio.wav", 3)
        (self.media / "preview.fcpxml").write_bytes(m.fcpxml_bytes(self.movie, self.geometry))
        self.refresh_receipts()

    def write_frames(self, colors):
        self.colors = colors
        for n, color in enumerate(colors, 1):
            name = f"frame-{n:04d}.png"
            Image.new("RGB", (320, 180), color).save(self.source / "frames" / name)
            shutil.copyfile(self.source / "frames" / name, self.media / "frames" / name)

    def metadata(self):
        return {"frames": 3, "fps": 24, "width": 320, "height": 180,
                "audio_samples_per_channel": 6000, "sample_rate": 48000, "channels": 2,
                "duration": "1/8", "video_codec": "prores_422",
                "audio_codec": "pcm_s16le", "matrix": "bt709"}

    def refresh_receipts(self):
        preview = b._frame_receipt(self.source, self.geometry)
        e4 = {"job_id": self.source_id, "policy": "E4-preview-v0.1",
              "state": "FIXTURE_COMPLETE", "exit_code": 0, "events": [],
              "preview_receipt": preview}
        e5 = {"job_id": self.media_id, "policy": "E5-media-v0.1",
              "state": "FIXTURE_COMPLETE", "exit_code": 0, "events": [],
              "signed_media_approval": {"job_sha256": "1" * 64, "source_job_id": self.source_id,
                   "source_receipt_sha256": p.digest(encode(e4)),
                   "source_manifest_sha256": preview["manifest_sha256"]},
              "media_receipt": {"metadata": self.metadata(), "quarantined": True,
                   "movie": {"bytes": self.movie.stat().st_size, "sha256": p.digest(self.movie.read_bytes())},
                   "audio_sha256": p.digest((self.media / "audio.wav").read_bytes()),
                   "fcpxml_sha256": p.digest((self.media / "preview.fcpxml").read_bytes())}}
        with FixtureWorker(self.root) as worker:
            worker._write("job-" + self.source_id + ".json", encode(e4))
            worker._write("job-" + self.media_id + ".json", encode(e5))
        self.job["input_assets"][0]["receipt_sha256"] = p.digest(encode(e5))

    def signed(self, job=None, changes=None, domain=q.DOMAIN, key=None):
        raw = encode(self.job if job is None else job)
        approval = {"schema_version": 1, "kind": "quality-approval", "issuer": "AIphaD0c",
                    "key_id": self.context.trust.key_id, "job_sha256": p.digest(raw),
                    "issued_at": self.now - 1, "expires_at": self.now + 120}
        approval.update(changes or {})
        body = encode(approval)
        return raw, body, (key or self.key).sign(domain + body)

    def verify(self, bundle=None, context=None, now=None):
        return q.verify_quality(*(bundle or self.signed()), context or self.context,
                                now=self.now if now is None else now)

    def run_quality(self, bundle=None):
        return q.run_approved_quality(self.root, *(bundle or self.signed()), self.context)

    def denied(self, bundle=None, context=None, now=None):
        with self.assertRaises(p.ProtocolError):
            self.verify(bundle, context, now)

    def control(self, value):
        with FixtureWorker(self.root) as worker:
            worker.set_fixture_control(value)

    def stage(self):
        return self.root / ("quality-" + self.job["job_id"])

    def record(self):
        return json.loads((self.root / ("job-" + self.job["job_id"] + ".json")).read_text())

    def disk(self, free=b.MIN_FREE + 1):
        return mock.patch.object(q.shutil, "disk_usage", return_value=SimpleNamespace(free=free))

    def probe(self):
        return {"streams": [
            {"codec_type": "video", "codec_name": "prores", "profile": "Standard",
             "pix_fmt": "yuv422p10le", "color_space": "bt709", "width": 320, "height": 180,
             "r_frame_rate": "24/1", "avg_frame_rate": "24/1", "nb_read_frames": "3",
             "start_pts": 0, "time_base": "1/12288", "duration_ts": 1536},
            {"codec_type": "audio", "codec_name": "pcm_s16le", "sample_rate": "48000",
             "channels": 2, "start_pts": 0, "time_base": "1/48000", "duration_ts": 6000},
        ]}

    def pcm(self):
        with wave.open(str(self.media / "audio.wav"), "rb") as wav:
            return wav.readframes(wav.getnframes())

    def decode_double(self, argv, **kwargs):
        self.assertIn(argv, [x[1] for x in q._commands(self.context)])
        self.assertEqual(kwargs["cwd"], self.stage())
        self.assertTrue(kwargs["start_new_session"])
        self.assertFalse(kwargs["shell"])
        self.assertEqual(set(kwargs["env"]), {"HOME", "TMPDIR", "XDG_CACHE_HOME", "LC_ALL"})
        self.assertEqual((self.stage() / "preview.mov").read_bytes(), self.movie.read_bytes())
        if argv[0] == str(self.ffprobe):
            raw = encode(self.probe())
        elif "rawvideo" in argv:
            raw = b"".join(Image.new("RGB", (320, 180), color).tobytes() for color in self.colors)
        else:
            raw = self.pcm()
        kwargs["stdout"].write(raw)
        kwargs["stdout"].flush()
        return SimpleNamespace(poll=lambda: 0, returncode=0)

    def test_signed_closed_quality(self):
        result = self.verify()
        self.assertEqual((result.width, result.height, result.frames), (320, 180, 3))
        self.assertEqual(result.media_job_id, self.media_id)
        for changes in ({"operation": "fixture.assemble_media"}, {"path": "/tmp/x"},
                        {"schema_version": True}, {"input_assets": []},
                        {"input_assets": [{"media_job_id": "../x", "receipt_sha256": "0" * 64}]}):
            self.denied(self.signed(dict(self.job, **changes)))
        for key, changes in (("parameters", {"frames": 121}), ("parameters", {"fps": 25}),
                             ("parameters", {"width": True}), ("limits", {"network": "allow"}),
                             ("limits", {"scratch_bytes": q.MAX_SCRATCH + 1}),
                             ("limits", {"timeout_ms": 600001}), ("limits", {"retries": 1})):
            job = copy.deepcopy(self.job)
            job[key].update(changes)
            self.denied(self.signed(job))

    def test_signature_domain_expiry_and_revocation(self):
        raw, body, sig = self.signed()
        self.denied((raw + b"\n", body, sig))
        self.denied((raw, body + b"\n", sig))
        self.denied(self.signed(domain=m.DOMAIN))
        self.denied(self.signed(domain=b.DOMAIN))
        self.denied(self.signed(key=Ed25519PrivateKey.generate()))
        self.denied(self.signed(changes={"issuer": "AIphaC0d"}))
        self.denied(self.signed(changes={"expires_at": self.now + 1}))
        self.denied(now=self.now + 121)
        trust = dataclasses.replace(self.context.trust,
                    revoked_job_sha256=frozenset({p.digest(raw)}))
        self.denied(context=dataclasses.replace(self.context, trust=trust))

    def test_success_and_cross_stage_replay(self):
        self.control("RUN")
        bundle = self.signed()
        with self.disk(), mock.patch.object(q.subprocess, "Popen", side_effect=self.decode_double) as launch:
            result = self.run_quality(bundle)
            self.assertEqual(launch.call_count, 3)
            self.assertEqual(result["state"], "FIXTURE_COMPLETE")
            report = result["quality_report"]
            self.assertEqual(report["decision"], "REVIEW_READY")
            self.assertFalse(report["publication_authorized"])
            self.assertEqual(report["video"]["max_source_mae"], 0)
            self.assertEqual(report["audio"]["samples_per_channel"], 6000)
            self.assertEqual(report["audio"]["peak"], [1200, 1200])
            self.assertTrue(report["artistic_review_required"])
            self.assertEqual(p.digest((self.stage() / "quality.json").read_bytes()), result["quality_report_sha256"])
            self.assertEqual(p.digest((self.stage() / "quality.txt").read_bytes()), result["quality_summary_sha256"])
            self.assertEqual(result, self.record())
            with self.assertRaisesRegex(q.QualityError, "job_replay"):
                self.run_quality(bundle)
        with FixtureWorker(self.root) as worker:
            with self.assertRaisesRegex(FixtureError, "job_replay"):
                worker.run_fixture(self.job["job_id"], 20, 1000)

    def test_stop_and_bad_signature_never_launch(self):
        self.control("STOP")
        raw, body, sig = self.signed()
        with mock.patch.object(q.subprocess, "Popen") as launch:
            with self.assertRaises(p.ProtocolError):
                self.run_quality((raw, body, sig[:-1]))
            result = self.run_quality()
            self.assertEqual(result["state"], "BLOCKED")
            self.assertEqual(result["quality_report"]["decision"], "QUARANTINED")
            launch.assert_not_called()

    def test_tampered_receipt_movie_or_sidecar_denied(self):
        self.control("RUN")
        for path in (self.root / ("job-" + self.media_id + ".json"),
                     self.movie, self.media / "audio.wav", self.media / "preview.fcpxml"):
            original = path.read_bytes()
            # A syntactically valid but byte-changed journal reaches E6;
            # a corrupt JSON journal is separately blocked by E2 recovery.
            path.write_bytes(original + (b"\n" if path.suffix == ".json" else b"x"))
            with self.disk(), mock.patch.object(q.subprocess, "Popen") as launch:
                result = self.run_quality()
                self.assertEqual(result["quality_report"]["decision"], "QUARANTINED")
                launch.assert_not_called()
            self.assertFalse((self.stage() / "quality.json").exists())
            path.write_bytes(original)
            self.job["job_id"] = uuid.uuid4().hex

    def test_corrupt_journal_latches_recovery_before_quality_claim(self):
        self.control("RUN")
        path = self.root / ("job-" + self.media_id + ".json")
        path.write_bytes(b"{broken")
        with self.disk(), mock.patch.object(q.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(FixtureError, "journal_recovery_required"):
                self.run_quality()
            launch.assert_not_called()
        self.assertTrue((self.root / "recovery-required").is_file())
        self.assertEqual((self.root / "control").read_bytes(), b"STOP")
        self.assertFalse((self.root / ("job-" + self.job["job_id"] + ".json")).exists())

    def test_copied_frame_changed_denied(self):
        self.control("RUN")
        Image.new("RGB", (320, 180), (1, 2, 3)).save(self.media / "frames/frame-0001.png")
        with self.disk(), mock.patch.object(q.subprocess, "Popen") as launch:
            result = self.run_quality()
            self.assertEqual(result["quality_report"]["reason"], "source_manifest_changed")
            launch.assert_not_called()

    def test_xml_wrong_uri_timing_or_doctype_denied(self):
        raw = (self.media / "preview.fcpxml").read_bytes()
        for changed in (raw.replace(b"1/8s", b"1/4s"),
                        raw.replace(self.movie.as_uri().encode(), b"https://example.invalid/a.mov"),
                        raw.replace(b"<!DOCTYPE fcpxml>", b"<!DOCTYPE fcpxml SYSTEM 'external'>")):
            with self.assertRaises(q.QualityError):
                q.inspect_xml(changed, self.movie, self.geometry)

    def test_xml_project_format_is_bound_and_legacy_receipts_remain_readable(self):
        raw = (self.media / "preview.fcpxml").read_bytes()
        header, _, body = raw.partition(b"<fcpxml")
        for changed in (
            raw.replace(b'<sequence format="r3"', b'<sequence format="r1"'),
            raw.replace(b'1-1-1 (Rec. 709)', b'6-1-6 (Rec. 601 (NTSC))'),
            raw.replace(b'audioRate="48k"', b'audioRate="44.1k"'),
        ):
            with self.assertRaisesRegex(q.QualityError, "xml_structure"):
                q.inspect_xml(changed, self.movie, self.geometry)

        root = ET.fromstring(b"<fcpxml" + body)
        resources = root.find("resources")
        resources.remove(resources.find("./format[@id='r3']"))
        sequence = root.find("./event/project/sequence")
        sequence.attrib["format"] = "r1"
        sequence.attrib.pop("audioLayout")
        sequence.attrib.pop("audioRate")
        q.inspect_xml(header + ET.tostring(root, encoding="utf-8"), self.movie, self.geometry)

    def test_probe_wrong_stream_timing_and_color(self):
        for index, changed in ((0, {"duration_ts": 1535}), (0, {"nb_read_frames": "2"}),
                               (0, {"color_space": "smpte170m"}), (1, {"duration_ts": 5999}),
                               (1, {"start_pts": 1}), (1, {"channels": True})):
            doc = self.probe()
            doc["streams"][index].update(changed)
            with self.assertRaises(q.QualityError):
                q.inspect_probe(encode(doc), self.geometry)

    def test_audio_missing_shifted_or_changed_samples_denied(self):
        raw = self.pcm()
        wav = (self.media / "audio.wav").read_bytes()
        for changed in (raw[:-4], bytes(len(raw)), b"\0\0\0\0" + raw[:-4],
                        b"\xff\x7f\xff\x7f" + raw[4:]):
            with self.assertRaises(q.QualityError):
                q.inspect_audio(changed, wav, self.geometry)

    def test_black_frames_quarantined(self):
        self.control("RUN")
        self.write_frames([(0, 0, 0)] * 3)
        self.refresh_receipts()
        with self.disk(), mock.patch.object(q.subprocess, "Popen", side_effect=self.decode_double):
            result = self.run_quality()
        self.assertEqual(result["quality_report"]["reason"], "black_frames")
        self.assertEqual(result["state"], "FAILED")

    def test_static_and_large_transition_require_review(self):
        self.control("RUN")
        self.write_frames([(50, 50, 50), (50, 50, 50), (200, 200, 200)])
        self.refresh_receipts()
        with self.disk(), mock.patch.object(q.subprocess, "Popen", side_effect=self.decode_double):
            result = self.run_quality()
        report = result["quality_report"]
        self.assertEqual(report["decision"], "REVIEW_REQUIRED")
        self.assertEqual(report["warnings"], ["near_static_transition", "large_frame_transition"])
        self.assertFalse(report["publication_authorized"])

    def test_decoded_picture_mismatch_and_short_decode(self):
        self.control("RUN")
        for data in (b"\x00" * (320 * 180 * 3 * 3), b"\x00" * 3):
            def altered(argv, **kwargs):
                if "rawvideo" in argv:
                    kwargs["stdout"].write(data)
                    kwargs["stdout"].flush()
                    return SimpleNamespace(poll=lambda: 0, returncode=0)
                return self.decode_double(argv, **kwargs)
            with self.disk(), mock.patch.object(q.subprocess, "Popen", side_effect=altered):
                result = self.run_quality()
            self.assertEqual(result["quality_report"]["decision"], "QUARANTINED")
            self.assertFalse((self.stage() / "quality.json").exists())
            self.job["job_id"] = uuid.uuid4().hex

    def test_disk_and_scratch_limits_before_decode(self):
        self.control("RUN")
        with self.disk(b.MIN_FREE - 1), mock.patch.object(q.subprocess, "Popen") as launch:
            self.assertEqual(self.run_quality()["quality_report"]["reason"], "disk_reserve")
            launch.assert_not_called()
        self.job["job_id"] = uuid.uuid4().hex
        self.job["limits"]["scratch_bytes"] = 1
        with self.disk(), mock.patch.object(q.subprocess, "Popen") as launch:
            self.assertEqual(self.run_quality()["quality_report"]["reason"], "scratch_budget")
            launch.assert_not_called()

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
        self.job["limits"]["timeout_ms"] = 1200
        with self.disk(), mock.patch.object(q.subprocess, "Popen", side_effect=launch):
            result = self.run_quality()
        self.assertEqual(result["quality_report"]["reason"], "timeout")
        self.assertTrue(children)
        self.assertIsNotNone(children[-1].poll())
        self.job["job_id"] = uuid.uuid4().hex
        self.job["limits"]["timeout_ms"] = 4000
        launched.clear()
        results, errors = [], []
        def execute():
            try:
                results.append(self.run_quality())
            except BaseException as exc:
                errors.append(exc)
        with self.disk(), mock.patch.object(q.subprocess, "Popen", side_effect=launch):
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
        self.assertEqual(results[0]["quality_report"]["decision"], "QUARANTINED")
        self.assertIsNotNone(children[-1].poll())

    @unittest.skipUnless(os.environ.get("AIPHAD0M_E6_CI_SMOKE") == "1",
                         "explicit disposable codec smoke only")
    def test_real_codec_quality_smoke(self):
        ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            self.skipTest("runner has no preinstalled FFmpeg/FFprobe")
        ffmpeg, ffprobe = Path(ffmpeg).resolve(), Path(ffprobe).resolve()
        self.context = dataclasses.replace(self.context, ffmpeg_path=ffmpeg, ffprobe_path=ffprobe,
                          ffmpeg_sha256=b._binary_digest(ffmpeg), ffprobe_sha256=b._binary_digest(ffprobe))
        self.job.update(ffmpeg_sha256=self.context.ffmpeg_sha256, ffprobe_sha256=self.context.ffprobe_sha256)
        self.job["limits"]["timeout_ms"] = 30000
        self.movie.unlink()
        subprocess.run(m._encode_command(self.context), cwd=self.media, env={"LC_ALL": "C"},
                       stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=20)
        self.refresh_receipts()
        self.control("RUN")
        with mock.patch.object(b, "MIN_FREE", 100 * 1024**2):
            result = self.run_quality()
        self.assertEqual(result["quality_report"]["decision"], "REVIEW_READY", result)
        self.assertEqual(result["quality_report"]["audio"]["samples_per_channel"], 6000)
        self.assertEqual(result["quality_report"]["video"]["frames"], 3)


if __name__ == "__main__":
    unittest.main()
