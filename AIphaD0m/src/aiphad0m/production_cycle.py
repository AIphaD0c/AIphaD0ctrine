"""E7 bounded synthetic production cycle, with separate Carbon approvals.

No signer, unattended service, real assets, production authority or export.
A trusted local test caller supplies all contexts and exact signed bundles.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
import time
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import blender_preview as b, fixture_worker, job_protocol as p
from . import media_pipeline as m, quality_gate as q
from .fixture_worker import FixtureError, FixtureWorker, JOB_ID

DOMAIN = b"AIphaD0m/E7/cycle-approval/v1\x00"
MAX_CYCLE_MS = 1_800_000
MAX_CYCLE_SCRATCH = 5 * 1024**3
STAGES = ("E4", "E5", "E6")
PENDING = ("AWAITING_E4", "AWAITING_E5", "AWAITING_E6")
TERMINAL = {"REVIEW_READY", "REVIEW_REQUIRED", "QUARANTINED"}
PLAN_FIELDS = {"schema_version", "cycle_id", "operation", "worker_id",
               "policy_sha256", "build_sha256", "context_sha256",
               "parameters", "stages", "limits"}
CYCLE_NAME = re.compile(r"cycle-([a-f0-9]{32})\.json\Z")
STAGE_DIR = {"E4": "render-", "E5": "media-", "E6": "quality-"}
STAGE_POLICY = {"E4": "E4-preview-v0.1", "E5": "E5-media-v0.1", "E6": "E6-quality-v0.1"}
STAGE_APPROVAL = {"E4": "signed_preview_approval", "E5": "signed_media_approval",
                  "E6": "signed_quality_approval"}


class CycleError(FixtureError):
    pass


def _require(condition, code):
    if not condition:
        raise CycleError(code)


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _id(value):
    return type(value) is str and JOB_ID.fullmatch(value) is not None


def cycle_build_sha256():
    paths = (Path(__file__), Path(q.__file__), Path(m.__file__), Path(b.__file__),
             b.SCENE, Path(p.__file__), Path(fixture_worker.__file__))
    return p.digest(b"AIphaD0m/E7/source-build/v1\x00" +
                    b"".join(hashlib.sha256(path.read_bytes()).digest() for path in paths))


@dataclass(frozen=True)
class TrustedCycleContext:
    """All pins come from trusted local setup, never from a job or proposal."""
    preview: b.TrustedPreviewContext
    media: m.TrustedMediaContext
    quality: q.TrustedQualityContext
    build_sha256: str

    def __post_init__(self):
        if (type(self.preview) is not b.TrustedPreviewContext
                or type(self.media) is not m.TrustedMediaContext
                or type(self.quality) is not q.TrustedQualityContext
                or not p._hex(self.build_sha256)):
            raise p.ProtocolError("invalid_cycle_context")
        trusts = (self.preview.trust, self.media.trust, self.quality.trust)
        first = trusts[0]
        if any((t.worker_id, t.policy_sha256, t.owner_public_key, t.revoked_key_ids,
                t.revoked_job_sha256) != (first.worker_id, first.policy_sha256,
                first.owner_public_key, first.revoked_key_ids, first.revoked_job_sha256)
               for t in trusts):
            raise p.ProtocolError("inconsistent_cycle_trust")
        if ((self.media.ffmpeg_path, self.media.ffmpeg_sha256, self.media.ffprobe_path,
             self.media.ffprobe_sha256) != (self.quality.ffmpeg_path, self.quality.ffmpeg_sha256,
             self.quality.ffprobe_path, self.quality.ffprobe_sha256)):
            raise p.ProtocolError("inconsistent_media_tools")

    @property
    def trust(self):
        return self.preview.trust

    @property
    def context_sha256(self):
        return p.digest(_encode({
            "worker_id": self.trust.worker_id, "owner_key_id": self.trust.key_id,
            "policy_sha256": self.trust.policy_sha256, "cycle_build": self.build_sha256,
            "preview_build": self.preview.trust.build_sha256,
            "media_build": self.media.trust.build_sha256,
            "quality_build": self.quality.trust.build_sha256,
            "blender": self.preview.blender_sha256, "ffmpeg": self.media.ffmpeg_sha256,
            "ffprobe": self.media.ffprobe_sha256,
        }))


@dataclass(frozen=True)
class Stage:
    job_id: str
    timeout_ms: int
    scratch_bytes: int
    output_bytes: int


@dataclass(frozen=True)
class VerifiedCycle:
    cycle_id: str
    width: int
    height: int
    frames: int
    stages: tuple[Stage, ...]
    timeout_ms: int
    scratch_bytes: int
    plan_sha256: str
    approval_sha256: str
    issued_at: int
    expires_at: int


def verify_cycle(plan_bytes, approval_bytes, signature, context, *, now=None):
    if type(context) is not TrustedCycleContext:
        raise p.ProtocolError("invalid_cycle_context")
    if (context.build_sha256 != cycle_build_sha256()
            or context.preview.trust.build_sha256 != b.preview_build_sha256()
            or context.media.trust.build_sha256 != m.media_build_sha256()
            or context.quality.trust.build_sha256 != q.quality_build_sha256()):
        raise p.ProtocolError("cycle_build_mismatch")
    trust = context.trust
    plan = p._object(plan_bytes, p.MAX_JOB_BYTES, PLAN_FIELDS)
    p._version(plan["schema_version"])
    if (plan["operation"] != "fixture.production_cycle" or not _id(plan["cycle_id"])
            or plan["worker_id"] != trust.worker_id or plan["policy_sha256"] != trust.policy_sha256
            or plan["build_sha256"] != context.build_sha256
            or plan["context_sha256"] != context.context_sha256):
        raise p.ProtocolError("cycle_context_mismatch")
    params = p._closed(plan["parameters"], {"width", "height", "frames", "fps"})
    w, h, frames = params["width"], params["height"], params["frames"]
    if (type(w) is not int or type(h) is not int or (w, h) not in b.SIZES
            or not b._integer(frames, 1, b.MAX_FRAMES)
            or type(params["fps"]) is not int or params["fps"] != 24):
        raise p.ProtocolError("cycle_parameters_denied")
    limits = p._closed(plan["limits"], {"timeout_ms", "scratch_bytes", "network",
                                      "provider_spend", "retries"})
    if (not b._integer(limits["timeout_ms"], 1, MAX_CYCLE_MS)
            or not b._integer(limits["scratch_bytes"], 1, MAX_CYCLE_SCRATCH)
            or limits["network"] != "deny" or type(limits["provider_spend"]) is not int
            or limits["provider_spend"] != 0 or type(limits["retries"]) is not int
            or limits["retries"] != 0):
        raise p.ProtocolError("cycle_limits_denied")
    if type(plan["stages"]) is not list or len(plan["stages"]) != 3:
        raise p.ProtocolError("cycle_stage_set")
    stages = []
    ids = {plan["cycle_id"]}
    for index, value in enumerate(plan["stages"]):
        value = p._closed(value, {"stage", "job_id", "timeout_ms", "scratch_bytes", "output_bytes"})
        if (value["stage"] != STAGES[index] or not _id(value["job_id"]) or value["job_id"] in ids
                or not b._integer(value["timeout_ms"], 1, b.MAX_TIMEOUT_MS)
                or not b._integer(value["scratch_bytes"], 1, q.MAX_SCRATCH if index == 2 else b.MAX_SCRATCH)):
            raise p.ProtocolError("cycle_stage_denied")
        output = value["output_bytes"]
        if (type(output) is not int or (index == 2 and output != 0)
                or (index < 2 and not 1 <= output <= min(b.MAX_OUTPUT, value["scratch_bytes"]))):
            raise p.ProtocolError("cycle_stage_output_denied")
        ids.add(value["job_id"])
        stages.append(Stage(value["job_id"], value["timeout_ms"], value["scratch_bytes"], output))
    if (sum(x.timeout_ms for x in stages) > limits["timeout_ms"]
            or sum(x.scratch_bytes for x in stages) > limits["scratch_bytes"]):
        raise p.ProtocolError("cycle_aggregate_budget")
    approval = p._object(approval_bytes, p.MAX_APPROVAL_BYTES, p.APPROVAL_FIELDS)
    p._version(approval["schema_version"])
    plan_sha = p.digest(plan_bytes)
    if (approval["kind"] != "cycle-approval" or approval["issuer"] != "AIphaD0c"
            or approval["key_id"] != trust.key_id or approval["job_sha256"] != plan_sha
            or trust.key_id in trust.revoked_key_ids or plan_sha in trust.revoked_job_sha256):
        raise p.ProtocolError("cycle_binding_or_revocation")
    issued, expires = approval["issued_at"], approval["expires_at"]
    if (type(issued) is not int or type(expires) is not int
            or not 0 <= issued < expires <= p.MAX_EPOCH
            or expires - issued > p.MAX_LEASE_SECONDS
            or limits["timeout_ms"] > (expires - issued) * 1000):
        raise p.ProtocolError("cycle_approval_window")
    now = time.time() if now is None else now
    if not issued <= now < expires:
        raise p.ProtocolError("cycle_approval_not_current")
    if type(signature) is not bytes or len(signature) != 64:
        raise p.ProtocolError("invalid_signature")
    try:
        Ed25519PublicKey.from_public_bytes(trust.owner_public_key).verify(signature, DOMAIN + approval_bytes)
    except (InvalidSignature, ValueError):
        raise p.ProtocolError("invalid_signature") from None
    return VerifiedCycle(plan["cycle_id"], w, h, frames, tuple(stages),
                         limits["timeout_ms"], limits["scratch_bytes"],
                         plan_sha, p.digest(approval_bytes), issued, expires)


def _cycle_lock(worker):
    fd = os.open("cycle.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                 0o600, dir_fd=worker.fd)
    try:
        info = os.fstat(fd)
        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                 and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600, "unsafe_cycle_lock")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise CycleError("cycle_busy") from None
        return fd
    except BaseException:
        os.close(fd)
        raise


def _control_epoch(worker):
    """Fingerprint the exact local RUN lease; a replacement invalidates the cycle."""
    try:
        fd = os.open("control", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=worker.fd)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600
                    or handle.read(4) != b"RUN"
                    or not 0 <= time.time() - info.st_mtime <= fixture_worker.RUN_LEASE_SECONDS):
                return None
            current = os.stat("control", dir_fd=worker.fd, follow_symlinks=False)
            fields = lambda x: (x.st_dev, x.st_ino, x.st_mtime_ns, x.st_ctime_ns)
            if fields(current) != fields(info):
                return None
            return p.digest(_encode(fields(info)))
    except (OSError, ValueError):
        return None


def _read_cycle(worker, name):
    raw, _ = worker._read(name)
    try:
        record = json.loads(raw, object_pairs_hook=p._unique, parse_constant=p._nonfinite)
        _require(type(record) is dict and CYCLE_NAME.fullmatch(name)
                 and record.get("cycle_id") == CYCLE_NAME.fullmatch(name).group(1)
                 and record.get("state") in set(PENDING) | TERMINAL | {"IN_FLIGHT"}
                 and type(record.get("events")) is list and type(record.get("completed")) is list
                 and type(record.get("started_at_ms")) is int and type(record.get("last_at_ms")) is int
                 and type(record.get("deadline_ms")) is int
                 and p._hex(record.get("run_epoch")), "cycle_journal_invalid")
        return record
    except (ValueError, RecursionError, TypeError):
        raise CycleError("cycle_journal_invalid") from None


def _save(worker, name, record, state, reason):
    record["last_at_ms"] = max(record["last_at_ms"], int(time.time() * 1000))
    record["publication_authorized"] = False
    worker._record(name, record, state, reason)


def _quarantine(worker, name, record, reason):
    record.pop("result", None)
    _save(worker, name, record, "QUARANTINED", reason)
    return record


def _recover_cycles(worker, current):
    names = [name for name in os.listdir(worker.fd) if name.startswith("cycle-")]
    _require(len(names) <= 1024, "cycle_journal_limit")
    now = int(time.time() * 1000)
    for name in sorted(names):
        try:
            record = _read_cycle(worker, name)
        except (OSError, FixtureError, p.ProtocolError):
            worker._latch_recovery()
            raise CycleError("cycle_recovery_required") from None
        state = record["state"]
        if state == "IN_FLIGHT":
            # Never rerun an interrupted stage or trust a PID in a journal.
            worker._latch_recovery()
            _quarantine(worker, name, record, "interrupted_cycle_manual_recovery")
            raise CycleError("cycle_recovery_required")
        if state in PENDING:
            if now < record["last_at_ms"]:
                worker._latch_recovery()
                _quarantine(worker, name, record, "clock_rollback")
                raise CycleError("cycle_recovery_required")
            if now >= record["deadline_ms"] or _control_epoch(worker) != record["run_epoch"]:

                _quarantine(worker, name, record, "cycle_expired_or_stopped")
            elif name != current:
                raise CycleError("another_cycle_pending")


def _open_cycle(worker, cycle, context):
    name = "cycle-" + cycle.cycle_id + ".json"
    _recover_cycles(worker, name)
    # E2's recovery scan must hold its own lock; never hold that lock during
    # adapter execution (adapters acquire it themselves).
    lock = worker._lock()
    try:
        worker._recover()
        if worker._present(name):
            record = _read_cycle(worker, name)
            _require(record.get("plan_sha256") == cycle.plan_sha256
                     and record.get("approval_sha256") == cycle.approval_sha256
                     and record.get("context_sha256") == context.context_sha256,
                     "cycle_plan_changed")
            _require(record["state"] in PENDING, "cycle_terminal")
        else:
            now = int(time.time() * 1000)
            epoch = _control_epoch(worker)
            _require(epoch is not None, "cycle_stopped")
            _require(now + cycle.timeout_ms <= cycle.expires_at * 1000, "cycle_budget_not_current")
            for stage, spec in zip(STAGES, cycle.stages):
                _require(not worker._present("job-" + spec.job_id + ".json")
                         and not worker._present(STAGE_DIR[stage] + spec.job_id), "stage_replay")
            record = {"cycle_id": cycle.cycle_id, "policy": "E7-cycle-v0.1",
                      "plan_sha256": cycle.plan_sha256, "approval_sha256": cycle.approval_sha256,
                      "context_sha256": context.context_sha256,
                      "owner_key_id": context.trust.key_id, "worker_id": context.trust.worker_id,
                      "build_sha256": context.build_sha256, "policy_sha256": context.trust.policy_sha256,
                      "started_at_ms": now, "last_at_ms": now, "deadline_ms": now + cycle.timeout_ms,
                      "run_epoch": epoch,
                      "completed": [], "events": [], "publication_authorized": False}
            _save(worker, name, record, PENDING[0], "signed_cycle_claimed")
        return name, record
    finally:
        os.close(lock)


def _check(worker, record, cycle, next_ms=0):
    now = int(time.time() * 1000)
    _require(now >= record["last_at_ms"] and now >= cycle.issued_at * 1000, "clock_rollback")
    _require(now < min(record["deadline_ms"], cycle.expires_at * 1000)
             and now + next_ms <= min(record["deadline_ms"], cycle.expires_at * 1000),
             "cycle_time_budget")
    _require(_control_epoch(worker) == record["run_epoch"], "cycle_stopped_or_lease_changed")


def _size(path, cap, check):
    total = entries = 0
    stack = [(path, 0)]
    while stack:
        directory, depth = stack.pop()
        _require(depth <= 8 and stat.S_ISDIR(directory.lstat().st_mode), "unsafe_cycle_stage")
        with os.scandir(directory) as children:
            for child in children:
                check()
                entries += 1
                _require(entries <= b.MAX_ENTRIES, "cycle_stage_entries")
                info = child.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    stack.append((Path(child.path), depth + 1))
                else:
                    _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "unsafe_cycle_stage")
                    total += info.st_size
                    _require(total <= cap, "cycle_scratch_budget")
    return total


def _receipt(worker, spec, stage, expected=None, expected_job=None, expected_approval=None):
    raw, _ = worker._read("job-" + spec.job_id + ".json")
    if expected is not None:
        _require(p.digest(raw) == expected, "stage_receipt_changed")
    try:
        value = json.loads(raw, object_pairs_hook=p._unique, parse_constant=p._nonfinite)
        _require(type(value) is dict and value.get("job_id") == spec.job_id
                 and value.get("policy") == STAGE_POLICY[stage]
                 and value.get("state") == "FIXTURE_COMPLETE"
                 and type(value.get("exit_code")) is int and value["exit_code"] == 0,
                 "stage_not_complete")
        approval = value[STAGE_APPROVAL[stage]]
        _require(p._hex(approval["job_sha256"]) and p._hex(approval["approval_sha256"])
                 and (expected_job is None or approval["job_sha256"] == expected_job)
                 and (expected_approval is None or approval["approval_sha256"] == expected_approval),
                 "stage_receipt_binding")
        return value, p.digest(raw)
    except (KeyError, TypeError, ValueError, RecursionError):
        raise CycleError("stage_receipt_invalid") from None


def _completed(worker, root, record, cycle, index):
    _require(type(record["completed"]) is list and len(record["completed"]) == index,
             "cycle_stage_order")
    receipts, used = [], 0
    for i, item in enumerate(record["completed"]):
        stage, spec = STAGES[i], cycle.stages[i]
        _require(type(item) is dict and set(item) == {"stage", "job_id", "receipt_sha256"}
                 and item["stage"] == stage and item["job_id"] == spec.job_id
                 and p._hex(item["receipt_sha256"]), "cycle_stage_order")
        value, raw_hash = _receipt(worker, spec, stage, item["receipt_sha256"])
        used += _size(root / (STAGE_DIR[stage] + spec.job_id), spec.scratch_bytes,
                      lambda: _check(worker, record, cycle))
        receipts.append((value, raw_hash))
    _require(used <= cycle.scratch_bytes, "cycle_scratch_budget")
    return receipts, used


def _next_job(cycle, context, index, receipts):
    spec = cycle.stages[index]
    child_context = (context.preview, context.media, context.quality)[index]
    geometry = {"width": cycle.width, "height": cycle.height, "frames": cycle.frames, "fps": 24}
    limits = {"timeout_ms": spec.timeout_ms, "scratch_bytes": spec.scratch_bytes,
              "network": "deny", "provider_spend": 0, "retries": 0}
    job = {"schema_version": 1, "job_id": spec.job_id,
           "worker_id": context.trust.worker_id, "policy_sha256": context.trust.policy_sha256,
           "build_sha256": child_context.trust.build_sha256}
    if index == 0:
        job.update(operation="fixture.render_preview", output_type="png_sequence",
                   template_id=b.TEMPLATE_ID, template_sha256=b.scene_sha256(),
                   blender_sha256=context.preview.blender_sha256, input_assets=[],
                   parameters=dict(geometry, device="CPU"),
                   limits=dict(limits, output_bytes=spec.output_bytes))
    elif index == 1:
        previous, raw_hash = receipts[0]
        manifest = previous["preview_receipt"]["manifest_sha256"]
        _require(p._hex(manifest), "preview_manifest_invalid")
        job.update(operation="fixture.assemble_media", output_type="prores_fcpxml",
                   template_id=m.TEMPLATE_ID, template_sha256=m.TEMPLATE_SHA256,
                   ffmpeg_sha256=context.media.ffmpeg_sha256, ffprobe_sha256=context.media.ffprobe_sha256,
                   input_assets=[{"source_job_id": cycle.stages[0].job_id,
                                  "receipt_sha256": raw_hash, "manifest_sha256": manifest}],
                   parameters=dict(geometry, audio="synthetic_pulse"),
                   limits=dict(limits, output_bytes=spec.output_bytes))
    else:
        job.update(operation="fixture.inspect_quality", output_type="quality_report",
                   template_id=q.TEMPLATE_ID, template_sha256=q.TEMPLATE_SHA256,
                   ffmpeg_sha256=context.quality.ffmpeg_sha256, ffprobe_sha256=context.quality.ffprobe_sha256,
                   input_assets=[{"media_job_id": cycle.stages[1].job_id,
                                  "receipt_sha256": receipts[1][1]}],
                   parameters=geometry, limits=limits)
    return _encode(job)


def _pending(worker, root, cycle, context, record):
    index = PENDING.index(record["state"])
    spec = cycle.stages[index]
    _check(worker, record, cycle, spec.timeout_ms)
    receipts, used = _completed(worker, root, record, cycle, index)
    _require(used + spec.scratch_bytes <= cycle.scratch_bytes, "cycle_scratch_budget")
    _require(not worker._present("job-" + spec.job_id + ".json")
             and not worker._present(STAGE_DIR[STAGES[index]] + spec.job_id), "stage_replay")
    return index, _next_job(cycle, context, index, receipts)


def prepare_next(root, plan_bytes, approval_bytes, signature, context):
    """Claim a signed cycle (once), return only the exact next job for Carbon."""
    cycle = verify_cycle(plan_bytes, approval_bytes, signature, context)
    root = Path(root).absolute()
    with FixtureWorker(root) as worker:
        lock = _cycle_lock(worker)
        try:
            name, record = _open_cycle(worker, cycle, context)
            try:
                index, job = _pending(worker, root, cycle, context, record)
                # Preparing the same proposal is idempotent and cannot grow
                # the event journal or extend the original cycle deadline.
                record["last_at_ms"] = max(record["last_at_ms"], int(time.time() * 1000))
                worker._write(name, _encode(record))
                return job
            except (OSError, FixtureError, KeyError, TypeError, ValueError):
                _quarantine(worker, name, record, "stage_preparation_denied")
                raise
        finally:
            os.close(lock)


def _final_report(worker, root, cycle, record, quality, check):
    report = quality["quality_report"]
    _require(type(report) is dict and report.get("decision") in {"REVIEW_READY", "REVIEW_REQUIRED"}
             and report.get("publication_authorized") is False
             and report.get("artistic_review_required") is True
             and report.get("stream_timing_verified") is True
             and report.get("fcpxml_structure_verified") is True, "quality_not_eligible")
    media, media_hash = _receipt(worker, cycle.stages[1], "E5", record["completed"][1]["receipt_sha256"])
    preview, preview_hash = _receipt(worker, cycle.stages[0], "E4", record["completed"][0]["receipt_sha256"])
    mr = media["media_receipt"]
    _require(report["source_media_receipt_sha256"] == media_hash
             and report["source_preview_receipt_sha256"] == preview_hash
             and report["source_manifest_sha256"] == preview["preview_receipt"]["manifest_sha256"]
             and report["source_movie_sha256"] == mr["movie"]["sha256"]
             and report["source_audio_sha256"] == mr["audio_sha256"]
             and report["source_fcpxml_sha256"] == mr["fcpxml_sha256"]
             and report["rules_sha256"] == q.TEMPLATE_SHA256, "quality_source_binding")
    quality_dir = root / ("quality-" + cycle.stages[2].job_id)
    media_dir = root / ("media-" + cycle.stages[1].job_id)
    raw = m._regular_bytes(quality_dir / "quality.json", q.MAX_REPORT)
    summary = m._regular_bytes(quality_dir / "quality.txt", q.MAX_REPORT)
    _require(p.digest(raw) == quality["quality_report_sha256"]
             and p.digest(summary) == quality["quality_summary_sha256"]
             and json.loads(raw) == report, "quality_report_changed")
    _require(m._file_receipt(media_dir / "preview.mov", b.MAX_OUTPUT, check) == mr["movie"]
             and p.digest(m._regular_bytes(media_dir / "audio.wav", q.MAX_AUDIO + 128)) == mr["audio_sha256"]
             and p.digest(m._regular_bytes(media_dir / "preview.fcpxml", q.MAX_XML)) == mr["fcpxml_sha256"],
             "final_media_changed")
    return report["decision"], {"quality_report_sha256": quality["quality_report_sha256"],
        "quality_summary_sha256": quality["quality_summary_sha256"], "movie_sha256": mr["movie"]["sha256"],
        "artistic_review_required": True, "publication_authorized": False}


def advance(root, plan_bytes, approval_bytes, signature, context,
            job_bytes, stage_approval_bytes, stage_signature):
    """Advance exactly one phase; caller must provide a fresh signed stage job."""
    cycle = verify_cycle(plan_bytes, approval_bytes, signature, context)
    root = Path(root).absolute()
    with FixtureWorker(root) as worker:
        lock = _cycle_lock(worker)
        try:
            name, record = _open_cycle(worker, cycle, context)
            try:
                index, expected = _pending(worker, root, cycle, context, record)
            except (OSError, FixtureError, KeyError, TypeError, ValueError):
                return _quarantine(worker, name, record, "stage_preparation_denied")
            if type(job_bytes) is not bytes or job_bytes != expected:
                raise p.ProtocolError("stage_job_not_exact_proposal")
            stage, spec = STAGES[index], cycle.stages[index]
            verifiers = (b.verify_preview, m.verify_media, q.verify_quality)
            adapters = (b.run_approved_preview, m.run_approved_media, q.run_approved_quality)
            child_context = (context.preview, context.media, context.quality)[index]
            verified = verifiers[index](job_bytes, stage_approval_bytes, stage_signature, child_context)
            if (verified.issued_at < cycle.issued_at or verified.expires_at > cycle.expires_at
                    or verified.expires_at * 1000 > record["deadline_ms"]
                    or verified.owner_key_id != context.trust.key_id):
                raise p.ProtocolError("stage_approval_outside_cycle")
            try:
                _check(worker, record, cycle, spec.timeout_ms)
                _save(worker, name, record, "IN_FLIGHT", stage + "_started")
                result = adapters[index](root, job_bytes, stage_approval_bytes, stage_signature, child_context)
                _check(worker, record, cycle)
                value, raw_hash = _receipt(worker, spec, stage, expected_job=p.digest(job_bytes),
                                           expected_approval=p.digest(stage_approval_bytes))
                _require(value == result, "stage_result_mismatch")
                record["completed"].append({"stage": stage, "job_id": spec.job_id, "receipt_sha256": raw_hash})
                _completed(worker, root, record, cycle, index + 1)
                if index < 2:
                    _save(worker, name, record, PENDING[index + 1], stage + "_complete")
                else:
                    decision, output = _final_report(worker, root, cycle, record, value,
                                                     lambda: _check(worker, record, cycle))
                    _check(worker, record, cycle)
                    record["result"] = output
                    _save(worker, name, record, decision, "quality_checked_private")
                return record
            except (OSError, FixtureError, p.ProtocolError, KeyError, TypeError, ValueError):
                return _quarantine(worker, name, record, stage + "_failed_or_stopped")
            except BaseException:
                worker._latch_recovery()
                _quarantine(worker, name, record, "cycle_supervisor_exception")
                raise
        finally:
            os.close(lock)
