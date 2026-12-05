"""E4 synthetic Blender preview adapter. Development/test use only.

A signed preview is not a D2 production capability. No external assets,
network intake, arbitrary script, shell command, or public export is accepted.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from PIL import Image

from . import fixture_worker, job_protocol as p
from .fixture_worker import FixtureError, FixtureWorker, JOB_ID

DOMAIN = b"AIphaD0m/E4/preview-approval/v1\x00"
TEMPLATE_ID = "e4-synthetic-cube-v1"
SCENE = Path(__file__).with_name("preview_scene.py")
SIZES = {(320, 180), (640, 360), (1280, 720)}
MAX_FRAMES = 120
MAX_TIMEOUT_MS = 600_000
MAX_SCRATCH = 5 * 1024**3
MAX_OUTPUT = 1024**3
MAX_FRAME_BYTES = 16 * 1024**2
MIN_FREE = 50 * 1024**3
MAX_ENTRIES = 2048
POLL_SECONDS = 0.1
JOB_FIELDS = p.JOB_FIELDS | {"blender_sha256"}
LIMIT_FIELDS = {"timeout_ms", "network", "provider_spend", "retries",
                "scratch_bytes", "output_bytes"}
PARAM_FIELDS = {"width", "height", "frames", "fps", "device"}


def scene_sha256():
    return p.digest(SCENE.read_bytes())


def preview_build_sha256():
    paths = (Path(__file__), SCENE, Path(p.__file__), Path(fixture_worker.__file__))
    return p.digest(b"AIphaD0m/E4/source-build/v1\x00" +
                    b"".join(hashlib.sha256(path.read_bytes()).digest() for path in paths))


@dataclass(frozen=True)
class TrustedPreviewContext:
    """Independently provisioned test context; never derived from job data."""
    trust: p.TrustedFixtureContext
    blender_path: Path
    blender_sha256: str

    def __post_init__(self):
        if (type(self.trust) is not p.TrustedFixtureContext
                or not isinstance(self.blender_path, Path)
                or not self.blender_path.is_absolute()
                or not p._hex(self.blender_sha256)):
            raise p.ProtocolError("invalid_preview_context")


@dataclass(frozen=True)
class VerifiedPreview:
    job_id: str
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
    template_sha256: str


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def verify_preview(job_bytes, approval_bytes, signature, context, *, now=None):
    if type(context) is not TrustedPreviewContext:
        raise p.ProtocolError("invalid_preview_context")
    trust = context.trust
    if trust.build_sha256 != preview_build_sha256():
        raise p.ProtocolError("local_build_mismatch")
    job = p._object(job_bytes, p.MAX_JOB_BYTES, JOB_FIELDS)
    p._version(job["schema_version"])
    if job["operation"] != "fixture.render_preview" or job["output_type"] != "png_sequence":
        raise p.ProtocolError("operation_not_allowed")
    if (type(job["job_id"]) is not str or JOB_ID.fullmatch(job["job_id"]) is None
            or job["worker_id"] != trust.worker_id
            or job["policy_sha256"] != trust.policy_sha256
            or job["build_sha256"] != trust.build_sha256
            or job["blender_sha256"] != context.blender_sha256):
        raise p.ProtocolError("local_context_mismatch")
    if job["template_id"] != TEMPLATE_ID or job["template_sha256"] != scene_sha256():
        raise p.ProtocolError("template_mismatch")
    if type(job["input_assets"]) is not list or job["input_assets"]:
        raise p.ProtocolError("assets_not_allowed")
    args = p._closed(job["parameters"], PARAM_FIELDS)
    w, h, frames = args["width"], args["height"], args["frames"]
    if (type(w) is not int or type(h) is not int or (w, h) not in SIZES
            or not _integer(frames, 1, MAX_FRAMES)
            or type(args["fps"]) is not int or args["fps"] != 24
            or args["device"] != "CPU"):
        raise p.ProtocolError("preview_parameters_denied")
    limits = p._closed(job["limits"], LIMIT_FIELDS)
    if (not _integer(limits["timeout_ms"], 1, MAX_TIMEOUT_MS)
            or not _integer(limits["scratch_bytes"], 1, MAX_SCRATCH)
            or not _integer(limits["output_bytes"], 1, MAX_OUTPUT)
            or limits["output_bytes"] > limits["scratch_bytes"]
            or limits["network"] != "deny"
            or type(limits["provider_spend"]) is not int or limits["provider_spend"] != 0
            or type(limits["retries"]) is not int or limits["retries"] != 0):
        raise p.ProtocolError("resource_limit_denied")

    approval = p._object(approval_bytes, p.MAX_APPROVAL_BYTES, p.APPROVAL_FIELDS)
    p._version(approval["schema_version"])
    job_sha = p.digest(job_bytes)
    if (approval["kind"] != "preview-approval" or approval["issuer"] != "AIphaD0c"
            or approval["key_id"] != trust.key_id
            or approval["job_sha256"] != job_sha
            or trust.key_id in trust.revoked_key_ids
            or job_sha in trust.revoked_job_sha256):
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
        Ed25519PublicKey.from_public_bytes(trust.owner_public_key).verify(
            signature, DOMAIN + approval_bytes)
    except (InvalidSignature, ValueError):
        raise p.ProtocolError("invalid_signature") from None
    return VerifiedPreview(job["job_id"], w, h, frames, limits["timeout_ms"],
                           limits["scratch_bytes"], limits["output_bytes"], job_sha,
                           p.digest(approval_bytes), issued, expires, trust.key_id,
                           job["template_sha256"])


def _binary_digest(path):
    """Measure an independently trusted, immutable executable, not an app bundle."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if (not stat.S_ISREG(info.st_mode) or not info.st_mode & 0o111
                    or not 0 < info.st_size <= 2 * 1024**3):
                raise FixtureError("unsafe_blender_executable")
            hashed = hashlib.sha256()
            while chunk := handle.read(1024 * 1024):
                hashed.update(chunk)
            after = os.fstat(handle.fileno())
            if (info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (
                    after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise FixtureError("blender_executable_changed")
            return hashed.hexdigest()
    except OSError:
        raise FixtureError("blender_executable_unavailable") from None


def _command(context, script, preview):
    # All executable and script paths come from the trusted local harness.
    return [str(context.blender_path), "--background", "--factory-startup",
            "--disable-autoexec", "--offline-mode", "--threads", "2",
            "--python-exit-code", "1", "--python", str(script), "--",
            str(preview.width), str(preview.height), str(preview.frames)]


def _check_stage(stage, preview):
    """Cooperative monitoring only. No hard filesystem quota is claimed."""
    total = output = entries = 0
    stack = [(stage, 0)]
    while stack:
        directory, depth = stack.pop()
        if depth > 8:
            raise FixtureError("stage_depth_limit")
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise FixtureError("unsafe_stage_directory")
        with os.scandir(directory) as items:
            for entry in items:
                entries += 1
                if entries > MAX_ENTRIES:
                    raise FixtureError("stage_entry_limit")
                info = entry.stat(follow_symlinks=False)
                path = Path(entry.path)
                if stat.S_ISDIR(info.st_mode):
                    stack.append((path, depth + 1))
                elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    total += info.st_size
                    if directory == stage / "frames" or stage / "frames" in path.parents:
                        output += info.st_size
                        if info.st_size > MAX_FRAME_BYTES:
                            raise FixtureError("frame_size_limit")
                else:
                    raise FixtureError("unsafe_stage_entry")
                if total > preview.scratch_bytes or output > preview.output_bytes:
                    raise FixtureError("stage_budget_exceeded")
    if shutil.disk_usage(stage).free < MIN_FREE:
        raise FixtureError("disk_reserve")
    return total, output


def _frame_receipt(stage, preview):
    expected = [f"frame-{n:04d}.png" for n in range(1, preview.frames + 1)]
    frames = stage / "frames"
    if not stat.S_ISDIR(frames.lstat().st_mode):
        raise FixtureError("unsafe_frame_directory")
    if sorted(x.name for x in frames.iterdir()) != expected:
        raise FixtureError("frame_set_mismatch")
    manifest = []
    for name in expected:
        path = frames / name
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or not 0 < info.st_size <= MAX_FRAME_BYTES):
                raise FixtureError("unsafe_frame")
            raw = handle.read(MAX_FRAME_BYTES + 1)
        if len(raw) != info.st_size:
            raise FixtureError("frame_changed")
        from io import BytesIO
        try:
            with Image.open(BytesIO(raw), formats=["PNG"]) as image:
                if image.size != (preview.width, preview.height) or image.mode != "RGB":
                    raise FixtureError("frame_format_mismatch")
                image.verify()
            with Image.open(BytesIO(raw), formats=["PNG"]) as image:
                image.load()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise FixtureError("frame_decode_failed") from None
        manifest.append({"name": name, "bytes": len(raw), "sha256": p.digest(raw)})
    return {"frames": len(manifest), "width": preview.width, "height": preview.height,
            "fps": 24, "bytes": sum(x["bytes"] for x in manifest),
            "manifest_sha256": p.digest(json.dumps(manifest, sort_keys=True,
                                                   separators=(",", ":")).encode()),
            "quarantined": True}


def run_approved_preview(root, job_bytes, approval_bytes, signature, context):
    """Explicit local test entry point, not an unattended or production runner.

    Same trusted private root and replay namespace as E2/E3. Output is always
    staged privately; neither success nor approval grants an export.
    """
    approved = verify_preview(job_bytes, approval_bytes, signature, context)
    root = Path(root).absolute()
    with FixtureWorker(root) as worker:
        lock = worker._lock()
        child = None
        record = None
        name = "job-" + approved.job_id + ".json"
        stage = root / ("render-" + approved.job_id)
        try:
            worker._recover()
            if worker._present(name) or worker._present(stage.name):
                raise FixtureError("job_replay")
            if verify_preview(job_bytes, approval_bytes, signature, context) != approved:
                raise FixtureError("preview_approval_changed")
            record = {"job_id": approved.job_id, "policy": "E4-preview-v0.1",
                      "events": [], "exit_code": None,
                      "signed_preview_approval": {
                          "job_sha256": approved.job_sha256,
                          "approval_sha256": approved.approval_sha256,
                          "owner_key_id": approved.owner_key_id,
                          "issued_at": approved.issued_at, "expires_at": approved.expires_at,
                          "worker_id": context.trust.worker_id,
                          "build_sha256": context.trust.build_sha256,
                          "policy_sha256": context.trust.policy_sha256,
                          "blender_sha256": context.blender_sha256,
                          "template_sha256": approved.template_sha256}}
            worker._record(name, record, "QUEUED", "synthetic_preview_only")
            if not worker._running_allowed():
                worker._record(name, record, "BLOCKED", "stop_or_invalid_control")
                return record
            if shutil.disk_usage(root).free < MIN_FREE:
                raise FixtureError("disk_reserve")
            if _binary_digest(context.blender_path) != context.blender_sha256:
                raise FixtureError("blender_digest_mismatch")
            # Trusted parent/private root; verify path still names opened root.
            opened, actual = os.fstat(worker.fd), root.lstat()
            if (opened.st_dev, opened.st_ino) != (actual.st_dev, actual.st_ino):
                raise FixtureError("root_changed")
            os.mkdir(stage.name, 0o700, dir_fd=worker.fd)
            for sub in ("frames", "home", "tmp"):
                (stage / sub).mkdir(mode=0o700)
            raw = SCENE.read_bytes()
            if p.digest(raw) != approved.template_sha256:
                raise FixtureError("scene_changed")
            script = stage / "scene.py"
            fd = os.open(script, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
            _check_stage(stage, approved)
            if not worker._running_allowed():
                worker._record(name, record, "CANCELLED", "stop_before_dispatch")
                return record
            if verify_preview(job_bytes, approval_bytes, signature, context) != approved:
                raise FixtureError("preview_approval_changed")
            worker._record(name, record, "RUNNING", "fixed_blender_cpu")
            # Recheck after the durable RUNNING receipt, before any child launch.
            if not worker._running_allowed():
                worker._record(name, record, "CANCELLED", "stop_before_dispatch")
                return record
            now = time.time()
            if not approved.issued_at <= now < approved.expires_at or now + approved.timeout_ms / 1000 > approved.expires_at:
                worker._record(name, record, "CANCELLED", "approval_before_dispatch")
                return record
            start = time.monotonic()
            deadline = start + approved.timeout_ms / 1000
            child = subprocess.Popen(
                _command(context, script, approved), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env={"HOME": str(stage / "home"), "TMPDIR": str(stage / "tmp"),
                     "XDG_CACHE_HOME": str(stage / "home"),
                     "BLENDER_USER_RESOURCES": str(stage / "home")},
                cwd=stage, start_new_session=True, close_fds=True, shell=False)
            while True:
                if not worker._running_allowed():
                    state, reason = "CANCELLED", "stop_during_render"
                    break
                if not approved.issued_at <= time.time() < approved.expires_at:
                    state, reason = "CANCELLED", "approval_expired_during_render"
                    break
                if time.monotonic() >= deadline:
                    state, reason = "FAILED", "timeout"
                    break
                _check_stage(stage, approved)
                if child.poll() is not None:
                    state, reason = ("FIXTURE_COMPLETE", "render_exit") if child.returncode == 0 else (
                        "FAILED", "renderer_exit")
                    break
                time.sleep(POLL_SECONDS)
            worker._terminate(child)
            record["exit_code"] = child.returncode
            record["elapsed_ms"] = int((time.monotonic() - start) * 1000)
            if state == "FIXTURE_COMPLETE":
                _check_stage(stage, approved)
                receipt = _frame_receipt(stage, approved)
                if not worker._running_allowed():
                    state, reason = "CANCELLED", "stop_before_receipt"
                elif not approved.issued_at <= time.time() < approved.expires_at:
                    state, reason = "CANCELLED", "approval_expired_before_receipt"
                elif time.monotonic() >= deadline:
                    state, reason = "FAILED", "timeout_before_receipt"
                else:
                    record["preview_receipt"] = receipt
                    reason = "synthetic_frames_checked_private"
            worker._record(name, record, state, reason)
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
                # Unexpected exceptions require manual recovery. Known limit
                # failures leave the claimed ID consumed and output quarantined.
                if not isinstance(exc, (FixtureError, p.ProtocolError)):
                    worker._latch_recovery()
                worker._record(name, record, "FAILED",
                               str(exc) if isinstance(exc, (FixtureError, p.ProtocolError))
                               else "preview_supervisor_exception")
            raise
        finally:
            os.close(lock)
