"""E5: signed offline synthetic media assembly; no production capability.

Only E4 fixture frames and locally generated PCM are accepted. No user media,
arbitrary FFmpeg options, remote resources, export, or Final Cut Pro control.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import struct
import subprocess
import time
import wave
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from fractions import Fraction
from io import BytesIO
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from PIL import Image

from . import blender_preview as b, fixture_worker, job_protocol as p
from .fixture_worker import FixtureError, FixtureWorker, JOB_ID

DOMAIN = b"AIphaD0m/E5/media-approval/v1\x00"
TEMPLATE_ID = "e5-prores-pcm-v1"
TEMPLATE_SHA256 = p.digest(b"prores_ks/profile2/yuv422p10le/pcm_s16le/stereo/48000/24fps/pulse-v1/fcpxml1.10")
JOB_FIELDS = p.JOB_FIELDS | {"ffmpeg_sha256", "ffprobe_sha256"}
SOURCE_FIELDS = {"source_job_id", "receipt_sha256", "manifest_sha256"}
PARAM_FIELDS = {"width", "height", "frames", "fps", "audio"}
LIMIT_FIELDS = b.LIMIT_FIELDS
SAMPLES_PER_FRAME = 2000
PROBE_MAX = 65536
POLL_SECONDS = 0.1


def media_build_sha256():
    paths = (Path(__file__), Path(b.__file__), b.SCENE, Path(p.__file__),
             Path(fixture_worker.__file__))
    return p.digest(b"AIphaD0m/E5/source-build/v1\x00" +
                    b"".join(hashlib.sha256(path.read_bytes()).digest() for path in paths))


@dataclass(frozen=True)
class TrustedMediaContext:
    trust: p.TrustedFixtureContext
    ffmpeg_path: Path
    ffmpeg_sha256: str
    ffprobe_path: Path
    ffprobe_sha256: str

    def __post_init__(self):
        if (type(self.trust) is not p.TrustedFixtureContext
                or not isinstance(self.ffmpeg_path, Path) or not self.ffmpeg_path.is_absolute()
                or not isinstance(self.ffprobe_path, Path) or not self.ffprobe_path.is_absolute()
                or not p._hex(self.ffmpeg_sha256) or not p._hex(self.ffprobe_sha256)):
            raise p.ProtocolError("invalid_media_context")


@dataclass(frozen=True)
class VerifiedMedia:
    job_id: str
    source_job_id: str
    source_receipt_sha256: str
    source_manifest_sha256: str
    width: int
    height: int
    frames: int
    timeout_ms: int
    scratch_bytes: int
    output_bytes: int
    job_sha256: str
    approval_sha256: str
    issued_at: int
    expires_at: int
    owner_key_id: str


def _job_id(value):
    return type(value) is str and JOB_ID.fullmatch(value) is not None


def verify_media(job_bytes, approval_bytes, signature, context, *, now=None):
    if type(context) is not TrustedMediaContext:
        raise p.ProtocolError("invalid_media_context")
    trust = context.trust
    if trust.build_sha256 != media_build_sha256():
        raise p.ProtocolError("local_build_mismatch")
    job = p._object(job_bytes, p.MAX_JOB_BYTES, JOB_FIELDS)
    p._version(job["schema_version"])
    if job["operation"] != "fixture.assemble_media" or job["output_type"] != "prores_fcpxml":
        raise p.ProtocolError("operation_not_allowed")
    if (not _job_id(job["job_id"]) or job["worker_id"] != trust.worker_id
            or job["build_sha256"] != trust.build_sha256 or job["policy_sha256"] != trust.policy_sha256
            or job["ffmpeg_sha256"] != context.ffmpeg_sha256 or job["ffprobe_sha256"] != context.ffprobe_sha256):
        raise p.ProtocolError("local_context_mismatch")
    if job["template_id"] != TEMPLATE_ID or job["template_sha256"] != TEMPLATE_SHA256:
        raise p.ProtocolError("template_mismatch")
    assets = job["input_assets"]
    if type(assets) is not list or len(assets) != 1:
        raise p.ProtocolError("source_not_allowed")
    source = p._closed(assets[0], SOURCE_FIELDS)
    if (not _job_id(source["source_job_id"]) or source["source_job_id"] == job["job_id"]
            or not p._hex(source["receipt_sha256"]) or not p._hex(source["manifest_sha256"])):
        raise p.ProtocolError("source_not_allowed")
    args = p._closed(job["parameters"], PARAM_FIELDS)
    w, h, frames = args["width"], args["height"], args["frames"]
    if (type(w) is not int or type(h) is not int or (w, h) not in b.SIZES
            or not b._integer(frames, 1, b.MAX_FRAMES)
            or type(args["fps"]) is not int or args["fps"] != 24
            or args["audio"] != "synthetic_pulse"):
        raise p.ProtocolError("media_parameters_denied")
    limits = p._closed(job["limits"], LIMIT_FIELDS)
    if (not b._integer(limits["timeout_ms"], 1, b.MAX_TIMEOUT_MS)
            or not b._integer(limits["scratch_bytes"], 1, b.MAX_SCRATCH)
            or not b._integer(limits["output_bytes"], 1, b.MAX_OUTPUT)
            or limits["output_bytes"] > limits["scratch_bytes"] or limits["network"] != "deny"
            or type(limits["provider_spend"]) is not int or limits["provider_spend"] != 0
            or type(limits["retries"]) is not int or limits["retries"] != 0):
        raise p.ProtocolError("resource_limit_denied")
    approval = p._object(approval_bytes, p.MAX_APPROVAL_BYTES, p.APPROVAL_FIELDS)
    p._version(approval["schema_version"])
    job_sha = p.digest(job_bytes)
    if (approval["kind"] != "media-approval" or approval["issuer"] != "AIphaD0c"
            or approval["key_id"] != trust.key_id or approval["job_sha256"] != job_sha
            or trust.key_id in trust.revoked_key_ids or job_sha in trust.revoked_job_sha256):
        raise p.ProtocolError("approval_binding_or_revocation")
    issued, expires = approval["issued_at"], approval["expires_at"]
    if (type(issued) is not int or type(expires) is not int
            or not 0 <= issued < expires <= p.MAX_EPOCH
            or expires - issued > p.MAX_LEASE_SECONDS):
        raise p.ProtocolError("invalid_approval_window")
    now = time.time() if now is None else now
    if not issued <= now < expires or now + limits["timeout_ms"] / 1000 > expires:
        raise p.ProtocolError("approval_not_current")
    if type(signature) is not bytes or len(signature) != 64:
        raise p.ProtocolError("invalid_signature")
    try:
        Ed25519PublicKey.from_public_bytes(trust.owner_public_key).verify(signature, DOMAIN + approval_bytes)
    except (InvalidSignature, ValueError):
        raise p.ProtocolError("invalid_signature") from None
    return VerifiedMedia(job["job_id"], source["source_job_id"], source["receipt_sha256"],
                         source["manifest_sha256"], w, h, frames, limits["timeout_ms"],
                         limits["scratch_bytes"], limits["output_bytes"], job_sha,
                         p.digest(approval_bytes), issued, expires, trust.key_id)


def _regular_bytes(path, maximum):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or not 0 < info.st_size <= maximum):
            raise FixtureError("unsafe_media_file")
        raw = handle.read(maximum + 1)
        after = os.fstat(handle.fileno())
        if (len(raw) != info.st_size or info.st_mtime_ns != after.st_mtime_ns
                or info.st_ctime_ns != after.st_ctime_ns):
            raise FixtureError("media_file_changed")
    return raw


def _write_new(path, raw):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(raw)


def _check_stage(stage, media):
    total = output = entries = 0
    stack = [(stage, 0)]
    while stack:
        directory, depth = stack.pop()
        if depth > 8 or not stat.S_ISDIR(directory.lstat().st_mode):
            raise FixtureError("unsafe_stage_directory")
        with os.scandir(directory) as items:
            for entry in items:
                entries += 1
                if entries > b.MAX_ENTRIES:
                    raise FixtureError("stage_entry_limit")
                info = entry.stat(follow_symlinks=False)
                path = Path(entry.path)
                if stat.S_ISDIR(info.st_mode):
                    stack.append((path, depth + 1))
                elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    total += info.st_size
                    if path.parent == stage and path.name in {"preview.mov", "preview.fcpxml"}:
                        output += info.st_size
                    if path.name == "probe.json" and info.st_size > PROBE_MAX:
                        raise FixtureError("probe_size_limit")
                else:
                    raise FixtureError("unsafe_stage_entry")
                if total > media.scratch_bytes or output > media.output_bytes:
                    raise FixtureError("stage_budget_exceeded")
    if shutil.disk_usage(stage).free < b.MIN_FREE:
        raise FixtureError("disk_reserve")


def _copy_e4_frames(worker, root, stage, media, check):
    raw, _ = worker._read("job-" + media.source_job_id + ".json")
    if p.digest(raw) != media.source_receipt_sha256:
        raise FixtureError("source_receipt_changed")
    try:
        receipt = json.loads(raw)
        source = receipt["preview_receipt"]
        approval = receipt["signed_preview_approval"]
        if (receipt["job_id"] != media.source_job_id or receipt["policy"] != "E4-preview-v0.1"
                or receipt["state"] != "FIXTURE_COMPLETE" or receipt["exit_code"] != 0
                or source["quarantined"] is not True
                or source["manifest_sha256"] != media.source_manifest_sha256
                or (source["width"], source["height"], source["frames"], source["fps"])
                != (media.width, media.height, media.frames, 24)
                or not p._hex(approval["job_sha256"])):
            raise FixtureError("source_receipt_ineligible")
    except (ValueError, KeyError, TypeError):
        raise FixtureError("source_receipt_ineligible") from None
    folder = root / ("render-" + media.source_job_id)
    frames = folder / "frames"
    for path in (folder, frames):
        if not stat.S_ISDIR(path.lstat().st_mode):
            raise FixtureError("unsafe_source_directory")
    expected = [f"frame-{n:04d}.png" for n in range(1, media.frames + 1)]
    if sorted(x.name for x in frames.iterdir()) != expected:
        raise FixtureError("source_frame_set_mismatch")
    manifest = []
    total = 0
    for name in expected:
        check()
        data = _regular_bytes(frames / name, b.MAX_FRAME_BYTES)
        total += len(data)
        if total > min(b.MAX_OUTPUT, media.scratch_bytes):
            raise FixtureError("source_budget_exceeded")
        try:
            with Image.open(BytesIO(data), formats=["PNG"]) as image:
                if image.size != (media.width, media.height) or image.mode != "RGB":
                    raise FixtureError("source_frame_format")
                image.verify()
            with Image.open(BytesIO(data), formats=["PNG"]) as image:
                image.load()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise FixtureError("source_frame_decode") from None
        manifest.append({"name": name, "bytes": len(data), "sha256": p.digest(data)})
        _write_new(stage / "frames" / name, data)
    if (total != source["bytes"] or p.digest(json.dumps(manifest, sort_keys=True,
            separators=(",", ":")).encode()) != media.source_manifest_sha256):
        raise FixtureError("source_manifest_changed")
    return manifest


def _synthetic_audio(path, frames):
    # A quiet, deterministic 10ms square pulse at the start of each video
    # frame; exactly 2000 stereo sample frames per video frame at 48 kHz.
    pulse = b"".join(struct.pack("<hh", a, a)
                     for n in range(480) for a in [1200 if n % 48 < 24 else -1200])
    block = pulse + bytes((SAMPLES_PER_FRAME - 480) * 4)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as handle, wave.open(handle, "wb") as wav:
        wav.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
        wav.writeframes(block * frames)
    return p.digest(_regular_bytes(path, 1024 * 1024 + 128))


def _encode_command(context):
    return [str(context.ffmpeg_path), "-nostdin", "-hide_banner", "-loglevel", "error", "-n",
            "-protocol_whitelist", "file", "-f", "image2", "-framerate", "24",
            "-start_number", "1", "-i", "frames/frame-%04d.png",
            "-protocol_whitelist", "file", "-f", "wav", "-i", "audio.wav",
            "-map", "0:v:0", "-map", "1:a:0", "-map_metadata", "-1", "-map_chapters", "-1",
            "-c:v", "prores_ks", "-profile:v", "2", "-pix_fmt", "yuv422p10le", "-threads", "2",
            "-vf", "scale=out_color_matrix=bt709:out_range=tv",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-movflags", "+write_colr",
            "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", "-f", "mov", "preview.mov"]


def _probe_command(context):
    return [str(context.ffprobe_path), "-v", "error", "-protocol_whitelist", "file", "-f", "mov",
            "-count_frames", "-show_entries",
            "stream=codec_type,codec_name,profile,pix_fmt,width,height,r_frame_rate,avg_frame_rate,"
            "nb_read_frames,sample_rate,channels,time_base,duration_ts,start_pts,color_space", "-of", "json", "preview.mov"]


def _stream_duration(stream):
    if type(stream["duration_ts"]) is not int or stream["duration_ts"] <= 0:
        raise FixtureError("media_duration_invalid")
    if type(stream["time_base"]) is not str or len(stream["time_base"]) > 32:
        raise FixtureError("media_duration_invalid")
    return Fraction(stream["time_base"]) * stream["duration_ts"]


def validate_probe(raw, media):
    if type(raw) is not bytes or not 0 < len(raw) <= PROBE_MAX:
        raise FixtureError("probe_size_limit")
    try:
        doc = json.loads(raw, object_pairs_hook=p._unique, parse_constant=p._nonfinite)
        streams = doc["streams"]
        if type(streams) is not list or len(streams) != 2:
            raise FixtureError("media_stream_set")
        video = next(s for s in streams if s["codec_type"] == "video")
        audio = next(s for s in streams if s["codec_type"] == "audio")
        duration = Fraction(media.frames, 24)
        if (video["codec_name"] != "prores" or video["profile"] != "Standard"
                or video["pix_fmt"] != "yuv422p10le" or video["color_space"] != "bt709"
                or (video["width"], video["height"]) != (media.width, media.height)
                or video["r_frame_rate"] != "24/1" or video["avg_frame_rate"] != "24/1"
                or video["nb_read_frames"] != str(media.frames)
                or type(video["start_pts"]) is not int or video["start_pts"] != 0
                or type(audio["start_pts"]) is not int or audio["start_pts"] != 0
                or audio["codec_name"] != "pcm_s16le" or audio["sample_rate"] != "48000"
                or type(audio["channels"]) is not int or audio["channels"] != 2
                or _stream_duration(video) != duration or _stream_duration(audio) != duration):
            raise FixtureError("media_stream_mismatch")
    except (ValueError, KeyError, TypeError, StopIteration, ZeroDivisionError, RecursionError):
        raise FixtureError("invalid_probe") from None
    return {"frames": media.frames, "fps": 24, "width": media.width, "height": media.height,
            "audio_samples_per_channel": media.frames * SAMPLES_PER_FRAME,
            "sample_rate": 48000, "channels": 2, "duration": str(duration),
            "video_codec": "prores_422", "audio_codec": "pcm_s16le", "matrix": "bt709"}


def fcpxml_bytes(movie, media):
    duration = Fraction(media.frames, 24)
    length = f"{duration.numerator}/{duration.denominator}s" if duration.denominator != 1 else f"{duration.numerator}s"
    tree = ET.Element("fcpxml", {"version": "1.10"})
    resources = ET.SubElement(tree, "resources")
    geometry = {"frameDuration": "1/24s", "width": str(media.width), "height": str(media.height)}
    ET.SubElement(resources, "format", {"id": "r1", **geometry})
    # Final Cut treats the custom project format separately from the source format.
    ET.SubElement(resources, "format", {"id": "r3", **geometry, "colorSpace": "1-1-1 (Rec. 709)"})
    asset = ET.SubElement(resources, "asset", {"id": "r2", "name": "E5 Synthetic Preview",
        "start": "0s", "duration": length, "hasVideo": "1", "hasAudio": "1",
        "format": "r1", "audioSources": "1", "audioChannels": "2", "audioRate": "48000"})
    ET.SubElement(asset, "media-rep", {"kind": "original-media", "src": movie.as_uri()})
    event = ET.SubElement(tree, "event", {"name": "AIphaD0m E5 Fixture"})
    project = ET.SubElement(event, "project", {"name": "Synthetic Preview"})
    sequence = ET.SubElement(project, "sequence", {"format": "r3", "duration": length,
                                                   "tcStart": "0s", "tcFormat": "NDF",
                                                   "audioLayout": "stereo", "audioRate": "48k"})
    spine = ET.SubElement(sequence, "spine")
    ET.SubElement(spine, "asset-clip", {"ref": "r2", "name": "E5 Synthetic Preview",
                                      "offset": "0s", "start": "0s", "duration": length})
    return b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + ET.tostring(tree, encoding="utf-8") + b"\n"


def _file_receipt(path, maximum, check):
    hashed = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= maximum:
            raise FixtureError("unsafe_output_file")
        total = 0
        while chunk := handle.read(1024 * 1024):
            check()
            total += len(chunk)
            if total > maximum:
                raise FixtureError("output_budget_exceeded")
            hashed.update(chunk)
        after = os.fstat(handle.fileno())
        if (total != info.st_size or info.st_mtime_ns != after.st_mtime_ns
                or info.st_ctime_ns != after.st_ctime_ns):
            raise FixtureError("output_file_changed")
    return {"sha256": hashed.hexdigest(), "bytes": total}


class MediaCancelled(FixtureError):
    pass


def run_approved_media(root, job_bytes, approval_bytes, signature, context):
    """Run only in a trusted, disposable local fixture root, never remotely."""
    media = verify_media(job_bytes, approval_bytes, signature, context)
    root = Path(root).absolute()
    with FixtureWorker(root) as worker:
        lock = worker._lock()
        child = None
        record = None
        name = "job-" + media.job_id + ".json"
        stage = root / ("media-" + media.job_id)
        try:
            worker._recover()
            if worker._present(name) or worker._present(stage.name):
                raise FixtureError("job_replay")
            if verify_media(job_bytes, approval_bytes, signature, context) != media:
                raise FixtureError("approval_changed")
            record = {"job_id": media.job_id, "policy": "E5-media-v0.1", "events": [],
                      "exit_code": None, "signed_media_approval": {
                          "job_sha256": media.job_sha256, "approval_sha256": media.approval_sha256,
                          "owner_key_id": media.owner_key_id, "issued_at": media.issued_at,
                          "expires_at": media.expires_at, "worker_id": context.trust.worker_id,
                          "build_sha256": context.trust.build_sha256, "policy_sha256": context.trust.policy_sha256,
                          "ffmpeg_sha256": context.ffmpeg_sha256, "ffprobe_sha256": context.ffprobe_sha256,
                          "source_job_id": media.source_job_id, "source_receipt_sha256": media.source_receipt_sha256,
                          "source_manifest_sha256": media.source_manifest_sha256}}
            worker._record(name, record, "QUEUED", "synthetic_media_only")
            if not worker._running_allowed():
                worker._record(name, record, "BLOCKED", "stop_or_invalid_control")
                return record
            start = time.monotonic()
            deadline = start + media.timeout_ms / 1000

            def check():
                if not worker._running_allowed():
                    raise MediaCancelled("stop_during_media")
                if not media.issued_at <= time.time() < media.expires_at:
                    raise MediaCancelled("approval_expired")
                if time.monotonic() >= deadline:
                    raise FixtureError("timeout")

            check()
            if shutil.disk_usage(root).free < b.MIN_FREE:
                raise FixtureError("disk_reserve")
            if (b._binary_digest(context.ffmpeg_path) != context.ffmpeg_sha256
                    or b._binary_digest(context.ffprobe_path) != context.ffprobe_sha256):
                raise FixtureError("media_binary_digest_mismatch")
            opened, actual = os.fstat(worker.fd), root.lstat()
            if (opened.st_dev, opened.st_ino) != (actual.st_dev, actual.st_ino):
                raise FixtureError("root_changed")
            os.mkdir(stage.name, 0o700, dir_fd=worker.fd)
            for sub in ("frames", "home", "tmp"):
                (stage / sub).mkdir(mode=0o700)
            _copy_e4_frames(worker, root, stage, media, check)
            audio_sha = _synthetic_audio(stage / "audio.wav", media.frames)
            _check_stage(stage, media)
            check()
            # Verify signature and current build again, with the remaining
            # time budget checked by the single monotonic deadline.
            approval = verify_media(job_bytes, approval_bytes, signature, context)
            if approval != media:
                raise FixtureError("approval_changed")
            worker._record(name, record, "RUNNING", "fixed_media_commands")
            env = {"HOME": str(stage / "home"), "TMPDIR": str(stage / "tmp"),
                   "XDG_CACHE_HOME": str(stage / "home"), "LC_ALL": "C"}

            def run(argv, stdout):
                nonlocal child
                check()
                child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=stdout,
                                         stderr=subprocess.DEVNULL, cwd=stage, env=env,
                                         start_new_session=True, close_fds=True, shell=False)
                while True:
                    check()
                    _check_stage(stage, media)
                    if child.poll() is not None:
                        record["exit_code"] = child.returncode
                        if child.returncode:
                            raise FixtureError("media_process_exit")
                        break
                    time.sleep(POLL_SECONDS)
                worker._terminate(child)
                child = None

            run(_encode_command(context), subprocess.DEVNULL)
            # Refuse non-regular or over-budget MOV before passing it to probe.
            movie = stage / "preview.mov"
            movie_record = _file_receipt(movie, media.output_bytes, check)
            fd = os.open(stage / "probe.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as probe:
                run(_probe_command(context), probe)
            metadata = validate_probe(_regular_bytes(stage / "probe.json", PROBE_MAX), media)
            if _file_receipt(movie, media.output_bytes, check) != movie_record:
                raise FixtureError("output_file_changed")
            xml = fcpxml_bytes(movie, media)
            _write_new(stage / "preview.fcpxml", xml)
            _check_stage(stage, media)
            check()
            record["media_receipt"] = {"metadata": metadata, "movie": movie_record,
                "fcpxml_sha256": p.digest(xml), "audio_sha256": audio_sha, "quarantined": True}
            record["elapsed_ms"] = int((time.monotonic() - start) * 1000)
            worker._record(name, record, "FIXTURE_COMPLETE", "media_checked_private")
            return record
        except BaseException as exc:
            if record is not None:
                try:
                    if child is not None:
                        worker._terminate(child)
                        record["exit_code"] = child.returncode
                except BaseException:
                    worker._latch_recovery()
                    worker._record(name, record, "FAILED", "termination_uncertain")
                    raise
                if isinstance(exc, MediaCancelled):
                    worker._record(name, record, "CANCELLED", str(exc))
                    return record
                if not isinstance(exc, (FixtureError, p.ProtocolError)):
                    worker._latch_recovery()
                worker._record(name, record, "FAILED", str(exc) if isinstance(exc, (FixtureError, p.ProtocolError))
                               else "media_supervisor_exception")
            raise
        finally:
            os.close(lock)
