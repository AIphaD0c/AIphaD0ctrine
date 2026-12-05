"""E6 independent synthetic media quality gate; no production/export authority."""
from __future__ import annotations

import hashlib
import json
import math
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
from PIL import Image, ImageChops

from . import blender_preview as b, fixture_worker, job_protocol as p, media_pipeline as m
from .fixture_worker import FixtureError, FixtureWorker, JOB_ID

DOMAIN = b"AIphaD0m/E6/quality-approval/v1\x00"
TEMPLATE_ID = "e6-synthetic-quality-v1"
RULES = {"black_luma_max": 16, "black_fraction_percent": 99,
         "freeze_mae_max": 0.25, "jump_mae_min": 80, "source_mae_max": 16,
         "sample_peak_max": 32766, "audio_rate": 48000, "fps": 24}
TEMPLATE_SHA256 = p.digest(json.dumps(RULES, sort_keys=True, separators=(",", ":")).encode())
JOB_FIELDS = p.JOB_FIELDS | {"ffmpeg_sha256", "ffprobe_sha256"}
MAX_XML = 16384
MAX_AUDIO = 120 * 2000 * 4
MAX_SCRATCH = 2 * 1024**3
MAX_REPORT = 8192
POLL_SECONDS = 0.1


class QualityError(FixtureError):
    pass


class QualityCancelled(QualityError):
    pass


def quality_build_sha256():
    paths = (Path(__file__), Path(m.__file__), Path(b.__file__), b.SCENE,
             Path(p.__file__), Path(fixture_worker.__file__))
    return p.digest(b"AIphaD0m/E6/source-build/v1\x00" +
                    b"".join(hashlib.sha256(path.read_bytes()).digest() for path in paths))


@dataclass(frozen=True)
class TrustedQualityContext:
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
            raise p.ProtocolError("invalid_quality_context")


@dataclass(frozen=True)
class VerifiedQuality:
    job_id: str
    media_job_id: str
    media_receipt_sha256: str
    width: int
    height: int
    frames: int
    timeout_ms: int
    scratch_bytes: int
    job_sha256: str
    approval_sha256: str
    issued_at: int
    expires_at: int
    owner_key_id: str


def _id(value):
    return type(value) is str and JOB_ID.fullmatch(value) is not None


def verify_quality(job_bytes, approval_bytes, signature, context, *, now=None):
    if type(context) is not TrustedQualityContext:
        raise p.ProtocolError("invalid_quality_context")
    trust = context.trust
    if trust.build_sha256 != quality_build_sha256():
        raise p.ProtocolError("local_build_mismatch")
    job = p._object(job_bytes, p.MAX_JOB_BYTES, JOB_FIELDS)
    p._version(job["schema_version"])
    if job["operation"] != "fixture.inspect_quality" or job["output_type"] != "quality_report":
        raise p.ProtocolError("operation_not_allowed")
    if (not _id(job["job_id"]) or job["worker_id"] != trust.worker_id
            or job["build_sha256"] != trust.build_sha256 or job["policy_sha256"] != trust.policy_sha256
            or job["ffmpeg_sha256"] != context.ffmpeg_sha256
            or job["ffprobe_sha256"] != context.ffprobe_sha256):
        raise p.ProtocolError("local_context_mismatch")
    if job["template_id"] != TEMPLATE_ID or job["template_sha256"] != TEMPLATE_SHA256:
        raise p.ProtocolError("template_mismatch")
    assets = job["input_assets"]
    if type(assets) is not list or len(assets) != 1:
        raise p.ProtocolError("source_not_allowed")
    source = p._closed(assets[0], {"media_job_id", "receipt_sha256"})
    if (not _id(source["media_job_id"]) or source["media_job_id"] == job["job_id"]
            or not p._hex(source["receipt_sha256"])):
        raise p.ProtocolError("source_not_allowed")
    args = p._closed(job["parameters"], {"width", "height", "frames", "fps"})
    w, h, frames = args["width"], args["height"], args["frames"]
    if (type(w) is not int or type(h) is not int or (w, h) not in b.SIZES
            or not b._integer(frames, 1, b.MAX_FRAMES)
            or type(args["fps"]) is not int or args["fps"] != 24):
        raise p.ProtocolError("quality_parameters_denied")
    limits = p._closed(job["limits"], {"timeout_ms", "scratch_bytes", "network", "provider_spend", "retries"})
    if (not b._integer(limits["timeout_ms"], 1, b.MAX_TIMEOUT_MS)
            or not b._integer(limits["scratch_bytes"], 1, MAX_SCRATCH)
            or limits["network"] != "deny" or type(limits["provider_spend"]) is not int
            or limits["provider_spend"] != 0 or type(limits["retries"]) is not int or limits["retries"] != 0):
        raise p.ProtocolError("resource_limit_denied")
    approval = p._object(approval_bytes, p.MAX_APPROVAL_BYTES, p.APPROVAL_FIELDS)
    p._version(approval["schema_version"])
    job_sha = p.digest(job_bytes)
    if (approval["kind"] != "quality-approval" or approval["issuer"] != "AIphaD0c"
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
    return VerifiedQuality(job["job_id"], source["media_job_id"], source["receipt_sha256"],
                           w, h, frames, limits["timeout_ms"], limits["scratch_bytes"],
                           job_sha, p.digest(approval_bytes), issued, expires, trust.key_id)


def _require(condition, code):
    if not condition:
        raise QualityError(code)


def _json(raw):
    try:
        value = json.loads(raw, object_pairs_hook=p._unique, parse_constant=p._nonfinite)
        _require(type(value) is dict, "invalid_evidence")
        return value
    except (ValueError, RecursionError):
        raise QualityError("invalid_evidence") from None


def _read_receipt(worker, identifier, expected):
    _require(_id(identifier) and p._hex(expected), "invalid_receipt_reference")
    raw, _ = worker._read("job-" + identifier + ".json")
    _require(p.digest(raw) == expected, "receipt_changed")
    value = _json(raw)
    _require(value.get("job_id") == identifier and value.get("state") == "FIXTURE_COMPLETE"
             and type(value.get("exit_code")) is int and value["exit_code"] == 0,
             "receipt_ineligible")
    return value


def _directory(path):
    _require(stat.S_ISDIR(path.lstat().st_mode), "unsafe_source_directory")


def _frame_manifest(directory, q, check):
    _directory(directory)
    names = [f"frame-{n:04d}.png" for n in range(1, q.frames + 1)]
    _require(sorted(x.name for x in directory.iterdir()) == names, "source_frame_set")
    entries, total = [], 0
    for name in names:
        check()
        raw = m._regular_bytes(directory / name, b.MAX_FRAME_BYTES)
        total += len(raw)
        _require(total <= b.MAX_OUTPUT, "source_budget")
        try:
            with Image.open(BytesIO(raw), formats=["PNG"]) as im:
                _require(im.size == (q.width, q.height) and im.mode == "RGB", "source_frame_format")
                im.verify()
            with Image.open(BytesIO(raw), formats=["PNG"]) as im:
                im.load()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise QualityError("source_frame_decode") from None
        entries.append({"name": name, "bytes": len(raw), "sha256": p.digest(raw)})
    return entries, total, p.digest(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode())


def _stage_movie(source, target, expected, check, scratch_limit):
    _require(type(expected) is dict and set(expected) == {"bytes", "sha256"}
             and p._hex(expected["sha256"]) and b._integer(expected["bytes"], 1, b.MAX_OUTPUT)
             and expected["bytes"] <= scratch_limit, "movie_receipt_invalid")
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as src:
        before = os.fstat(src.fileno())
        _require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
                 and before.st_size == expected["bytes"], "movie_size_or_type")
        out = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        digest, total = hashlib.sha256(), 0
        with os.fdopen(out, "wb") as dst:
            while chunk := src.read(1024 * 1024):
                check()
                total += len(chunk)
                _require(total <= expected["bytes"], "movie_size_or_type")
                digest.update(chunk)
                dst.write(chunk)
        after = os.fstat(src.fileno())
    _require(total == expected["bytes"] and digest.hexdigest() == expected["sha256"]
             and (before.st_mtime_ns, before.st_ctime_ns) == (after.st_mtime_ns, after.st_ctime_ns),
             "movie_changed")


def inspect_xml(raw, movie, q):
    # Only the exact closed E5 interchange structure is allowed, not arbitrary XML.
    header = b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n'
    _require(type(raw) is bytes and len(raw) <= MAX_XML and raw.startswith(header), "xml_header")
    body = raw[len(header):]
    _require(b"<!" not in body and b"<?" not in body, "xml_external_content")
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise QualityError("xml_invalid") from None
    duration = Fraction(q.frames, 24)
    length = str(duration) + "s"
    def node(element, tag, attrs, children):
        _require(element.tag == tag and element.attrib == attrs and len(element) == children
                 and not (element.text or "").strip() and not (element.tail or "").strip(),
                 "xml_structure")
        return element
    node(root, "fcpxml", {"version": "1.10"}, 2)
    # Older E5 receipts reference one format for both the source and sequence.
    legacy = len(root[0]) == 2
    resources = node(root[0], "resources", {}, 2 if legacy else 3)
    geometry = {"frameDuration": "1/24s", "width": str(q.width), "height": str(q.height)}
    node(resources[0], "format", {"id": "r1", **geometry}, 0)
    if not legacy:
        node(resources[1], "format", {"id": "r3", **geometry, "colorSpace": "1-1-1 (Rec. 709)"}, 0)
    asset = node(resources[-1], "asset", {"id": "r2", "name": "E5 Synthetic Preview",
        "start": "0s", "duration": length, "hasVideo": "1", "hasAudio": "1",
        "format": "r1", "audioSources": "1", "audioChannels": "2", "audioRate": "48000"}, 1)
    node(asset[0], "media-rep", {"kind": "original-media", "src": movie.as_uri()}, 0)
    event = node(root[1], "event", {"name": "AIphaD0m E5 Fixture"}, 1)
    project = node(event[0], "project", {"name": "Synthetic Preview"}, 1)
    sequence_attributes = {"format": "r1" if legacy else "r3", "duration": length,
                           "tcStart": "0s", "tcFormat": "NDF"}
    if not legacy:
        sequence_attributes.update(audioLayout="stereo", audioRate="48k")
    sequence = node(project[0], "sequence", sequence_attributes, 1)
    spine = node(sequence[0], "spine", {}, 1)
    node(spine[0], "asset-clip", {"ref": "r2", "name": "E5 Synthetic Preview",
                                   "offset": "0s", "start": "0s", "duration": length}, 0)


def inspect_probe(raw, q):
    # Independently check the newly probed MOV, not the E5 probe JSON.
    try:
        streams = _json(raw)["streams"]
        _require(type(streams) is list and len(streams) == 2, "stream_set")
        video = next(x for x in streams if x["codec_type"] == "video")
        audio = next(x for x in streams if x["codec_type"] == "audio")
        for stream in (video, audio):
            _require(type(stream["start_pts"]) is int and stream["start_pts"] == 0
                     and type(stream["duration_ts"]) is int and stream["duration_ts"] > 0
                     and type(stream["time_base"]) is str and len(stream["time_base"]) <= 32
                     and Fraction(stream["time_base"]) * stream["duration_ts"] == Fraction(q.frames, 24),
                     "stream_timing")
        _require(video["codec_name"] == "prores" and video["profile"] == "Standard"
                 and video["pix_fmt"] == "yuv422p10le" and video["color_space"] == "bt709"
                 and type(video["width"]) is int and type(video["height"]) is int
                 and (video["width"], video["height"]) == (q.width, q.height)
                 and video["r_frame_rate"] == video["avg_frame_rate"] == "24/1"
                 and video["nb_read_frames"] == str(q.frames), "video_stream_mismatch")
        _require(audio["codec_name"] == "pcm_s16le" and audio["sample_rate"] == "48000"
                 and type(audio["channels"]) is int and audio["channels"] == 2,
                 "audio_stream_mismatch")
    except (ValueError, TypeError, KeyError, StopIteration, ZeroDivisionError, OverflowError):
        raise QualityError("invalid_probe") from None


def inspect_audio(raw, wav_raw, q):
    _require(len(raw) == q.frames * 2000 * 4, "decoded_audio_length")
    try:
        with wave.open(BytesIO(wav_raw), "rb") as wav:
            _require((wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes(),
                      wav.getcomptype()) == (2, 2, 48000, q.frames * 2000, "NONE"), "wav_format")
            original = wav.readframes(wav.getnframes())
    except (wave.Error, EOFError):
        raise QualityError("wav_invalid") from None
    # Independently reconstruct the fixed E5 synthetic sample pattern.
    pulse = b"".join(struct.pack("<hh", x, x)
                     for n in range(480) for x in [1200 if n % 48 < 24 else -1200])
    expected = (pulse + bytes(1520 * 4)) * q.frames
    _require(raw == original == expected, "audio_content_or_sync")
    peak, squares, nonzero = [0, 0], [0, 0], 0
    for left, right in struct.iter_unpack("<hh", raw):
        peak[0], peak[1] = max(peak[0], abs(left)), max(peak[1], abs(right))
        squares[0] += left * left
        squares[1] += right * right
        nonzero += bool(left or right)
    _require(max(peak) <= RULES["sample_peak_max"] and nonzero > 0, "audio_clip_or_silence")
    count = q.frames * 2000
    return {"samples_per_channel": count, "peak": peak,
            "rms_dbfs": [round(20 * math.log10(math.sqrt(s / count) / 32768), 3) for s in squares],
            "nonzero_sample_frames": nonzero, "channel_balance_db": 0.0,
            "exact_synthetic_pcm": True, "decoded_pcm_sha256": p.digest(raw)}


def _mae(first, second):
    histogram = ImageChops.difference(first, second).histogram()
    return sum((i % 256) * value for i, value in enumerate(histogram)) / (first.width * first.height * 3)


def inspect_video(path, source_dir, entries, q, check):
    frame_bytes = q.width * q.height * 3
    previous = None
    decoded_hash = hashlib.sha256()
    black, frozen, jumps, max_error = 0, 0, 0, 0.0
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                 and info.st_size == frame_bytes * q.frames, "decoded_video_length")
        for entry in entries:
            check()
            raw = handle.read(frame_bytes)
            _require(len(raw) == frame_bytes, "decoded_video_length")
            decoded_hash.update(raw)
            image = Image.frombytes("RGB", (q.width, q.height), raw)
            source = m._regular_bytes(source_dir / entry["name"], b.MAX_FRAME_BYTES)
            _require(p.digest(source) == entry["sha256"], "source_frame_changed")
            with Image.open(BytesIO(source), formats=["PNG"]) as original:
                original.load()
                max_error = max(max_error, _mae(image, original))
            hist = image.convert("L").histogram()
            black += sum(hist[:RULES["black_luma_max"] + 1]) * 100 >= (
                q.width * q.height * RULES["black_fraction_percent"])
            if previous is not None:
                delta = _mae(image, previous)
                frozen += delta <= RULES["freeze_mae_max"]
                jumps += delta >= RULES["jump_mae_min"]
            previous = image
        _require(not handle.read(1), "decoded_video_length")
    _require(max_error <= RULES["source_mae_max"], "decoded_source_mismatch")
    _require(black == 0, "black_frames")
    warnings = []
    if frozen:
        warnings.append("near_static_transition")
    if jumps:
        warnings.append("large_frame_transition")
    return {"frames": q.frames, "black_frames": black, "near_static_transitions": frozen,
            "large_transitions": jumps, "max_source_mae": round(max_error, 4),
            "decoded_rgb_sha256": decoded_hash.hexdigest()}, warnings


def _commands(context):
    base = [str(context.ffmpeg_path), "-nostdin", "-v", "error", "-xerror",
            "-protocol_whitelist", "file", "-f", "mov", "-i", "preview.mov"]
    probe = [str(context.ffprobe_path), "-v", "error", "-protocol_whitelist", "file", "-f", "mov",
             "-count_frames", "-show_entries",
             "stream=codec_type,codec_name,profile,pix_fmt,width,height,r_frame_rate,avg_frame_rate,"
             "nb_read_frames,sample_rate,channels,time_base,duration_ts,start_pts,color_space",
             "-of", "json", "preview.mov"]
    video = base + ["-map", "0:v:0", "-an", "-sn", "-dn", "-vf",
                    "scale=in_color_matrix=bt709:in_range=tv", "-pix_fmt", "rgb24",
                    "-fps_mode", "passthrough", "-threads", "2", "-f", "rawvideo", "pipe:1"]
    audio = base + ["-map", "0:a:0", "-vn", "-sn", "-dn", "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1"]
    return (("probe.json", probe), ("video.rgb", video), ("audio.pcm", audio))


def run_approved_quality(root, job_bytes, approval_bytes, signature, context):
    """Read-only source inspection; writes only an isolated scratch/report and journal."""
    q = verify_quality(job_bytes, approval_bytes, signature, context)
    root = Path(root).absolute()
    with FixtureWorker(root) as worker:
        lock = worker._lock()
        child, record = None, None
        name = "job-" + q.job_id + ".json"
        stage = root / ("quality-" + q.job_id)
        try:
            worker._recover()
            _require(not worker._present(name) and not worker._present(stage.name), "job_replay")
            _require(verify_quality(job_bytes, approval_bytes, signature, context) == q, "approval_changed")
            record = {"job_id": q.job_id, "policy": "E6-quality-v0.1", "events": [], "exit_code": None,
                      "signed_quality_approval": {"job_sha256": q.job_sha256, "approval_sha256": q.approval_sha256,
                      "owner_key_id": q.owner_key_id, "issued_at": q.issued_at, "expires_at": q.expires_at,
                      "worker_id": context.trust.worker_id, "build_sha256": context.trust.build_sha256,
                      "policy_sha256": context.trust.policy_sha256, "ffmpeg_sha256": context.ffmpeg_sha256,
                      "ffprobe_sha256": context.ffprobe_sha256, "media_job_id": q.media_job_id,
                      "media_receipt_sha256": q.media_receipt_sha256}}
            worker._record(name, record, "QUEUED", "synthetic_quality_only")
            if not worker._running_allowed():
                record["quality_report"] = {"decision": "QUARANTINED", "reason": "stop_or_invalid_control",
                                            "publication_authorized": False}
                worker._record(name, record, "BLOCKED", "stop_or_invalid_control")
                return record
            start = time.monotonic()
            deadline = start + q.timeout_ms / 1000
            def check():
                if not worker._running_allowed() or not q.issued_at <= time.time() < q.expires_at:
                    raise QualityCancelled("stop_or_approval_expired")
                _require(time.monotonic() < deadline, "timeout")
            check()
            _require(shutil.disk_usage(root).free >= b.MIN_FREE, "disk_reserve")
            _require(b._binary_digest(context.ffmpeg_path) == context.ffmpeg_sha256
                     and b._binary_digest(context.ffprobe_path) == context.ffprobe_sha256, "binary_digest_mismatch")
            media = _read_receipt(worker, q.media_job_id, q.media_receipt_sha256)
            try:
                mr, sa = media["media_receipt"], media["signed_media_approval"]
                _require(media["policy"] == "E5-media-v0.1" and mr["quarantined"] is True
                         and p._hex(sa["job_sha256"]) and p._hex(mr["fcpxml_sha256"])
                         and p._hex(mr["audio_sha256"]), "media_receipt_ineligible")
                expected_metadata = {"frames": q.frames, "fps": 24, "width": q.width, "height": q.height,
                    "audio_samples_per_channel": q.frames * 2000, "sample_rate": 48000, "channels": 2,
                    "duration": str(Fraction(q.frames, 24)), "video_codec": "prores_422",
                    "audio_codec": "pcm_s16le", "matrix": "bt709"}
                _require(mr["metadata"] == expected_metadata, "media_receipt_metadata_mismatch")
                source_id, source_hash, manifest_hash = (sa["source_job_id"], sa["source_receipt_sha256"],
                                                        sa["source_manifest_sha256"])
                e4 = _read_receipt(worker, source_id, source_hash)
                pr = e4["preview_receipt"]
                _require(e4["policy"] == "E4-preview-v0.1" and pr["quarantined"] is True
                         and pr["manifest_sha256"] == manifest_hash
                         and (pr["width"], pr["height"], pr["frames"], pr["fps"]) ==
                         (q.width, q.height, q.frames, 24), "preview_receipt_ineligible")
            except (KeyError, TypeError):
                raise QualityError("source_chain_invalid") from None
            media_dir, source_dir = root / ("media-" + q.media_job_id), root / ("render-" + source_id)
            _directory(media_dir)
            _directory(source_dir)
            entries, total, actual = _frame_manifest(source_dir / "frames", q, check)
            copied, copied_total, copied_hash = _frame_manifest(media_dir / "frames", q, check)
            _require(actual == copied_hash == manifest_hash and entries == copied
                     and total == copied_total == pr["bytes"], "source_manifest_changed")
            wav_raw = m._regular_bytes(media_dir / "audio.wav", MAX_AUDIO + 128)
            xml = m._regular_bytes(media_dir / "preview.fcpxml", MAX_XML)
            _require(p.digest(wav_raw) == mr["audio_sha256"] and p.digest(xml) == mr["fcpxml_sha256"],
                     "media_sidecar_changed")
            movie = media_dir / "preview.mov"
            inspect_xml(xml, movie, q)
            opened, actual_root = os.fstat(worker.fd), root.lstat()
            _require((opened.st_dev, opened.st_ino) == (actual_root.st_dev, actual_root.st_ino), "root_changed")
            os.mkdir(stage.name, 0o700, dir_fd=worker.fd)
            for sub in ("home", "tmp"):
                (stage / sub).mkdir(mode=0o700)
            raw_video_size = q.frames * q.width * q.height * 3
            audio_size = q.frames * 2000 * 4
            _require(type(mr["movie"]) is dict and b._integer(mr["movie"].get("bytes"), 1, b.MAX_OUTPUT)
                     and mr["movie"]["bytes"] + raw_video_size + audio_size + m.PROBE_MAX + MAX_REPORT
                     <= q.scratch_bytes, "scratch_budget")
            _stage_movie(movie, stage / "preview.mov", mr["movie"], check, q.scratch_bytes)
            env = {"HOME": str(stage / "home"), "TMPDIR": str(stage / "tmp"),
                   "XDG_CACHE_HOME": str(stage / "home"), "LC_ALL": "C"}
            def budget():
                total, count = 0, 0
                stack = [(stage, 0)]
                while stack:
                    directory, depth = stack.pop()
                    _require(depth <= 8 and stat.S_ISDIR(directory.lstat().st_mode), "unsafe_scratch")
                    for item in directory.iterdir():
                        count += 1
                        _require(count <= b.MAX_ENTRIES, "scratch_entry_limit")
                        info = item.lstat()
                        if stat.S_ISDIR(info.st_mode):
                            stack.append((item, depth + 1))
                        else:
                            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "unsafe_scratch")
                            total += info.st_size
                            cap = {"probe.json": m.PROBE_MAX, "video.rgb": raw_video_size,
                                   "audio.pcm": audio_size}.get(item.name, q.scratch_bytes)
                            _require(info.st_size <= cap and total <= q.scratch_bytes, "scratch_budget")
                _require(shutil.disk_usage(stage).free >= b.MIN_FREE, "disk_reserve")
            budget()
            _require(verify_quality(job_bytes, approval_bytes, signature, context) == q, "approval_changed")
            worker._record(name, record, "RUNNING", "independent_decode")
            for filename, argv in _commands(context):
                check()
                fd = os.open(stage / filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "wb") as output:
                    child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=output,
                        stderr=subprocess.DEVNULL, cwd=stage, env=env, shell=False,
                        start_new_session=True, close_fds=True)
                    while True:
                        check()
                        budget()
                        if child.poll() is not None:
                            record["exit_code"] = child.returncode
                            _require(child.returncode == 0, "decoder_failed")
                            break
                        time.sleep(POLL_SECONDS)
                    worker._terminate(child)
                    child = None
                if filename == "probe.json":
                    inspect_probe(m._regular_bytes(stage / filename, m.PROBE_MAX), q)
            audio = inspect_audio(m._regular_bytes(stage / "audio.pcm", audio_size), wav_raw, q)
            video, warnings = inspect_video(stage / "video.rgb", source_dir / "frames", entries, q, check)
            _require(m._file_receipt(stage / "preview.mov", b.MAX_OUTPUT, check) == mr["movie"],
                     "staged_movie_changed")
            # Verify original evidence still matches before making the report.
            _read_receipt(worker, q.media_job_id, q.media_receipt_sha256)
            _read_receipt(worker, source_id, source_hash)
            _require(m._file_receipt(movie, b.MAX_OUTPUT, check) == mr["movie"], "movie_changed")
            _require(p.digest(m._regular_bytes(media_dir / "audio.wav", MAX_AUDIO + 128)) == mr["audio_sha256"]
                     and p.digest(m._regular_bytes(media_dir / "preview.fcpxml", MAX_XML)) == mr["fcpxml_sha256"],
                     "media_sidecar_changed")
            _require(_frame_manifest(source_dir / "frames", q, check)[2] == manifest_hash
                     and _frame_manifest(media_dir / "frames", q, check)[2] == manifest_hash,
                     "source_manifest_changed")
            check()
            report = {"schema_version": 1, "decision": "REVIEW_REQUIRED" if warnings else "REVIEW_READY",
                      "publication_authorized": False, "source_media_receipt_sha256": q.media_receipt_sha256,
                      "source_movie_sha256": mr["movie"]["sha256"], "source_manifest_sha256": manifest_hash,
                      "source_preview_receipt_sha256": source_hash, "source_audio_sha256": mr["audio_sha256"],
                      "source_fcpxml_sha256": mr["fcpxml_sha256"],
                      "rules_sha256": TEMPLATE_SHA256, "video": video, "audio": audio, "warnings": warnings,
                      "stream_timing_verified": True, "fcpxml_structure_verified": True,
                      "artistic_review_required": True, "actual_fcp_import_verified": False}
            raw = json.dumps(report, sort_keys=True, indent=2).encode()
            _require(len(raw) <= MAX_REPORT, "report_limit")
            summary = ("E6 synthetic quality report\nDecision: " + report["decision"] +
                       "\nVideo frames: " + str(video["frames"]) +
                       "\nMaximum source RGB MAE: " + str(video["max_source_mae"]) +
                       "\nAudio samples/channel: " + str(audio["samples_per_channel"]) +
                       "\nWarnings: " + (", ".join(warnings) or "none") +
                       "\nCarbon artistic review required. No publication authorized.\n")
            _require(len(raw) + len(summary.encode("utf-8")) <= MAX_REPORT, "report_limit")
            m._write_new(stage / "quality.json", raw)
            m._write_new(stage / "quality.txt", summary.encode("utf-8"))
            budget()
            check()
            record["quality_report"] = report
            record["quality_report_sha256"] = p.digest(raw)
            record["quality_summary_sha256"] = p.digest(summary.encode("utf-8"))
            record["elapsed_ms"] = int((time.monotonic() - start) * 1000)
            worker._record(name, record, "FIXTURE_COMPLETE", "quality_checked_private")
            return record
        except BaseException as exc:
            if record is None:
                raise
            try:
                if child is not None:
                    worker._terminate(child)
                    record["exit_code"] = child.returncode
            except BaseException:
                worker._latch_recovery()
                worker._record(name, record, "FAILED", "termination_uncertain")
                raise
            known = isinstance(exc, (FixtureError, p.ProtocolError, OSError))
            reason = str(exc) if isinstance(exc, (FixtureError, p.ProtocolError)) else "quality_io_or_supervisor_error"
            record.pop("quality_report_sha256", None)
            record.pop("quality_summary_sha256", None)
            # A candidate report without a successful journal receipt is never eligible.
            if stage.is_dir() and not stage.is_symlink():
                for filename in ("quality.json", "quality.txt"):
                    try:
                        (stage / filename).unlink()
                    except OSError:
                        pass
            record["quality_report"] = {"schema_version": 1, "decision": "QUARANTINED",
                                        "publication_authorized": False, "reason": reason}
            if not known:
                worker._latch_recovery()
            worker._record(name, record, "CANCELLED" if isinstance(exc, QualityCancelled) else "FAILED", reason)
            if not known:
                raise
            return record
        finally:
            os.close(lock)
