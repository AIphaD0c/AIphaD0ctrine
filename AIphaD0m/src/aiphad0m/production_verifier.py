"""Verify F7 production approvals on the owner host. No signing or dispatch."""
from __future__ import annotations

import hashlib
import os
import re
import stat
import time
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import job_protocol as p

OPERATION = "run_bounded_local_production_cycle"
PLAN_DOMAIN = b"AIphaD0m/F7/production-plan-approval/v1\0"
STAGE_DOMAIN = b"AIphaD0m/F7/production-stage-approval/v1\0"
STAGES = ("E4", "E5", "E6")
DAY_DOMAIN = b"AIphaD0m/F/production-day-grant/v1\0"
DAY_KIND = "f-phase-day-grant"
DAY_FIELDS = {"schema_version", "kind", "issuer", "key_id", "worker_id", "policy_sha256",
              "build_sha256", "toolchain_sha256", "issued_at", "expires_at", "plan_sha256s"}
CONTINUATION_FIELDS = {"prior_plan_sha256", "e4_receipt_sha256"}

MAX_REVOCATION_AGE = 3600
MAX_TRUST_BYTES = 16_384
KEY_FIELDS = {"schema_version", "issuer", "algorithm", "public_key_raw_hex", "key_id_sha256",
              "purpose", "recovery_test"}
REVOCATION_FIELDS = {"schema_version", "issuer", "key_id", "state", "checked_at", "expires_at",
                     "revoked_key_ids", "revoked_payload_sha256", "revoked_approval_sha256"}
PLAN_FIELDS = {"schema_version", "operation", "cycle_id", "worker_id", "policy_sha256",
               "build_sha256", "toolchain_sha256", "assets", "output_id", "parameters",
               "stages", "limits"}
STAGE_FIELDS = {"schema_version", "stage", "cycle_id", "job_id", "plan_sha256",
                "predecessor_receipt_sha256"}
ID = re.compile(r"[0-9a-f]{32}\Z")


def require(condition, reason):
    if not condition:
        raise p.ProtocolError(reason)


def integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def identifier(value):
    return type(value) is str and ID.fullmatch(value) is not None


def owner_record(directory, name):
    """Read an owner-controlled regular file without following either final symlink."""
    try:
        directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            parent = os.fstat(directory_fd)
            require(parent.st_uid == os.getuid() and stat.S_IMODE(parent.st_mode) == 0o700,
                    "unsafe_trust_directory")
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                        and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1,
                        "unsafe_trust_record")
                return stream.read(MAX_TRUST_BYTES + 1)
        finally:
            os.close(directory_fd)
    except OSError:
        raise p.ProtocolError("trust_record_unavailable") from None


@dataclass(frozen=True)
class TrustStore:
    """Locations and fingerprint are pinned by the owner host, never by a request."""
    directory: os.PathLike
    key_id: str

    def public_key(self):
        record = p._object(owner_record(self.directory, "carbon-ed25519.json"),
                           MAX_TRUST_BYTES, KEY_FIELDS)
        p._version(record["schema_version"])
        require(p._hex(self.key_id) and p._hex(record["public_key_raw_hex"])
                and record["issuer"] == "AIphaD0c" and record["algorithm"] == "Ed25519"
                and record["purpose"] == "bounded_local_approval"
                and record["recovery_test"] == "challenge_verified", "invalid_carbon_trust")
        public = bytes.fromhex(record["public_key_raw_hex"])
        require(hashlib.sha256(public).hexdigest() == self.key_id == record["key_id_sha256"],
                "carbon_fingerprint_mismatch")
        return Ed25519PublicKey.from_public_bytes(public)

    def revocation(self, now):
        data = p._object(owner_record(self.directory, "production-revocation.json"),
                         MAX_TRUST_BYTES, REVOCATION_FIELDS)
        p._version(data["schema_version"])
        require(data["issuer"] == "AIphaD0c" and data["key_id"] == self.key_id,
                "revocation_identity_mismatch")
        require(data["state"] == "confirmed", "revocation_unconfirmed")
        checked, expires = data["checked_at"], data["expires_at"]
        require(integer(checked, 0, p.MAX_EPOCH) and integer(expires, 0, p.MAX_EPOCH)
                and checked <= now < expires <= checked + MAX_REVOCATION_AGE,
                "revocation_not_current")
        for field in ("revoked_key_ids", "revoked_payload_sha256", "revoked_approval_sha256"):
            values = data[field]
            require(type(values) is list and all(p._hex(value) for value in values)
                    and len(values) == len(set(values)), "invalid_revocation_record")
        require(self.key_id not in data["revoked_key_ids"], "carbon_key_revoked")
        return data


@dataclass(frozen=True)
class ProductionContext:
    worker_id: str
    policy_sha256: str
    build_sha256: str
    toolchain_sha256: str
    envelope: dict
    trust: TrustStore


@dataclass(frozen=True)
class VerifiedPlan:
    cycle_id: str
    stage_ids: tuple
    sha256: str
    issued_at: int
    expires_at: int


def _approval(key_id, public, revocation, raw, signed, signature, kind, domain, now, timeout_ms):
    doc = p._object(signed, p.MAX_APPROVAL_BYTES, p.APPROVAL_FIELDS)
    p._version(doc["schema_version"])
    payload_sha = p.digest(raw)
    require(doc["issuer"] == "AIphaD0c" and doc["kind"] == kind
            and doc["key_id"] == key_id and doc["job_sha256"] == payload_sha,
            "approval_binding_mismatch")
    require(payload_sha not in revocation["revoked_payload_sha256"]
            and p.digest(signed) not in revocation["revoked_approval_sha256"], "approval_revoked")
    issued, expires = doc["issued_at"], doc["expires_at"]
    require(integer(issued, 0, p.MAX_EPOCH) and integer(expires, 0, p.MAX_EPOCH)
            and issued <= now < expires <= issued + p.MAX_LEASE_SECONDS
            and now + timeout_ms / 1000 <= expires, "approval_not_current")
    require(type(signature) is bytes and len(signature) == 64, "invalid_signature")
    try:
        public.verify(signature, domain + signed)
    except InvalidSignature:
        raise p.ProtocolError("invalid_signature") from None
    return issued, expires


def approval_document(signed):
    """Parse either a single approval or the closed daily grant format."""
    try:
        doc = p._object(signed, MAX_TRUST_BYTES, p.APPROVAL_FIELDS)
    except p.ProtocolError as exc:
        if str(exc) != "unknown_or_missing_field":
            raise
        try:
            return p._object(signed, MAX_TRUST_BYTES, DAY_FIELDS)
        except p.ProtocolError as grant_error:
            if str(grant_error) != "unknown_or_missing_field":
                raise
            return p._object(signed, MAX_TRUST_BYTES, DAY_FIELDS | {"continuation"})
    require(len(signed) <= p.MAX_APPROVAL_BYTES, "invalid_document_size")
    return doc


def _verify_day_grant(doc, raw, signed, signature, context, public, revocation, now, timeout_ms):
    policy = context.envelope.get("f_phase_day_grant")
    require(policy is not None and policy["mode"] == "signed_plan_manifest",
            "day_grant_disabled")
    require(doc.keys() in (DAY_FIELDS, DAY_FIELDS | {"continuation"}), "invalid_day_grant")
    p._version(doc["schema_version"])
    if "continuation" in doc:
        binding = p._closed(doc["continuation"], CONTINUATION_FIELDS)
        require(context.envelope.get("completed_e4_continuation") is True
                and all(p._hex(value) for value in binding.values()), "invalid_day_continuation")
        require(not any(value in revocation["revoked_payload_sha256"] for value in binding.values()),
                "approval_revoked")
    require(doc["issuer"] == "AIphaD0c" and doc["key_id"] == context.trust.key_id,
            "approval_binding_mismatch")
    for field in ("worker_id", "policy_sha256", "build_sha256", "toolchain_sha256"):
        require(doc[field] == getattr(context, field), "day_grant_context_mismatch")
    plans = doc["plan_sha256s"]
    require(type(plans) is list and 1 <= len(plans) <= policy["max_plans"]
            and all(p._hex(plan) for plan in plans) and len(set(plans)) == len(plans)
            and p.digest(raw) in plans, "day_grant_plan_not_listed")
    require(p.digest(raw) not in revocation["revoked_payload_sha256"]
            and p.digest(signed) not in revocation["revoked_approval_sha256"], "approval_revoked")
    issued, expires = doc["issued_at"], doc["expires_at"]
    require(integer(issued, policy["not_before"], policy["expires_at"] - 1)
            and integer(expires, issued + 1, policy["expires_at"])
            and issued <= now < expires and now + timeout_ms / 1000 <= expires,
            "day_grant_not_current")
    require(type(signature) is bytes and len(signature) == 64, "invalid_signature")
    try:
        public.verify(signature, DAY_DOMAIN + signed)
    except InvalidSignature:
        raise p.ProtocolError("invalid_signature") from None
    return issued, expires


def verify_plan(raw, signed, signature, context, *, now=None):
    """Verify a new production plan against current trust and the pinned context."""
    now = time.time() if now is None else now
    public = context.trust.public_key()
    revocation = context.trust.revocation(now)
    return _verify_plan(raw, signed, signature, context, public, revocation, now, admitting=True)


def _verify_plan(raw, signed, signature, context, public, revocation, now, *, admitting):
    plan = p._object(raw, p.MAX_JOB_BYTES, PLAN_FIELDS)
    p._version(plan["schema_version"])
    envelope = context.envelope  # Must come from the strict D2 policy loader.
    require(plan["operation"] == OPERATION and identifier(plan["cycle_id"])
            and p._identity(plan["worker_id"]) and plan["worker_id"] == context.worker_id
            and p._identity(plan["output_id"]), "invalid_production_identity")
    for field in ("policy_sha256", "build_sha256", "toolchain_sha256"):
        require(p._hex(plan[field]) and plan[field] == getattr(context, field),
                "production_context_mismatch")
    assets = plan["assets"]
    require(type(assets) is list and 1 <= len(assets) <= 32, "invalid_asset_set")
    ids = set()
    for entry in assets:
        asset = p._closed(entry, {"asset_id", "sha256", "rights_sha256"})
        require(p._identity(asset["asset_id"]) and asset["asset_id"] not in ids
                and p._hex(asset["sha256"]) and p._hex(asset["rights_sha256"]), "invalid_asset_binding")
        ids.add(asset["asset_id"])

    params = p._closed(plan["parameters"], {"width", "height", "frames", "fps"})
    require((params["width"], params["height"]) in ((320, 180), (640, 360), (1280, 720))
            and integer(params["width"], 1, envelope["max_width"])
            and integer(params["height"], 1, envelope["max_height"])
            and integer(params["frames"], 1, envelope["max_frames"])
            and integer(params["fps"], 24, 24), "production_geometry_denied")
    if envelope.get("first_run_only") is True:
        require((params["width"], params["height"], params["frames"]) == (320, 180, 24)
                and ids == {"visual", "audio"} and plan["output_id"] == "private-review",
                "first_production_scope_mismatch")
    limits = p._closed(plan["limits"], {"timeout_ms", "scratch_bytes", "network",
                                       "external_spend", "retries"})
    require(integer(limits["timeout_ms"], 1, envelope["max_cycle_ms"])
            and integer(limits["scratch_bytes"], 1, envelope["max_cycle_scratch_bytes"])
            and limits["network"] == "deny" and integer(limits["external_spend"], 0, 0)
            and integer(limits["retries"], 0, 0), "production_limits_denied")
    require(type(plan["stages"]) is list and len(plan["stages"]) == len(STAGES),
            "production_stage_set")
    jobs = {plan["cycle_id"]}
    stage_ids = []
    total_time = total_scratch = 0
    for stage, entry in zip(STAGES, plan["stages"]):
        spec = p._closed(entry, {"stage", "job_id", "timeout_ms", "scratch_bytes", "output_bytes"})
        output_cap = (min(spec["scratch_bytes"], envelope.get("max_stage_output_bytes", 1024**3))
                      if type(spec["scratch_bytes"]) is int else 0)
        require(spec["stage"] == stage and identifier(spec["job_id"]) and spec["job_id"] not in jobs
                and integer(spec["timeout_ms"], 1, envelope["max_stage_ms"])
                and integer(spec["scratch_bytes"], 1, 2 * 1024**3 if stage == "E6"
                            else envelope["max_cycle_scratch_bytes"])
                and (integer(spec["output_bytes"], 0, 0) if stage == "E6"
                     else integer(spec["output_bytes"], 1, output_cap)), "production_stage_denied")
        jobs.add(spec["job_id"])
        stage_ids.append(spec["job_id"])
        total_time += spec["timeout_ms"]
        total_scratch += spec["scratch_bytes"]
    require(total_time <= limits["timeout_ms"] and total_scratch <= limits["scratch_bytes"],
            "production_aggregate_budget")
    timeout_ms = limits["timeout_ms"] if admitting else 0
    doc = approval_document(signed)
    if doc["kind"] == DAY_KIND:
        issued, expires = _verify_day_grant(doc, raw, signed, signature, context, public,
                                            revocation, now, timeout_ms)
    else:
        issued, expires = _approval(
            context.trust.key_id, public, revocation, raw, signed, signature,
            "production-plan-approval", PLAN_DOMAIN, now, timeout_ms)
    return VerifiedPlan(plan["cycle_id"], tuple(stage_ids), p.digest(raw), issued, expires)


def verify_stage(raw, signed, signature, context, *, plan_bundle, expected_stage,
                 predecessor_receipt_sha256, cycle_deadline, now=None):
    """Recheck the plan and current trust. Stage and receipt come from the host journal."""
    now = time.time() if now is None else now
    public = context.trust.public_key()
    revocation = context.trust.revocation(now)
    plan = _verify_plan(*plan_bundle, context, public, revocation, now, admitting=False)
    stage = p._object(raw, p.MAX_JOB_BYTES, STAGE_FIELDS)
    p._version(stage["schema_version"])
    require(expected_stage in STAGES, "invalid_expected_stage")
    index = STAGES.index(expected_stage)
    require(stage["stage"] == expected_stage and stage["cycle_id"] == plan.cycle_id
            and stage["job_id"] == plan.stage_ids[index] and stage["plan_sha256"] == plan.sha256
            and stage["predecessor_receipt_sha256"] == predecessor_receipt_sha256
            and (predecessor_receipt_sha256 is None if index == 0 else
                 p._hex(predecessor_receipt_sha256)), "production_stage_binding_mismatch")
    plan_doc = p._object(plan_bundle[0], p.MAX_JOB_BYTES, PLAN_FIELDS)
    timeout_ms = plan_doc["stages"][index]["timeout_ms"]
    require(integer(cycle_deadline, 0, p.MAX_EPOCH), "stage_outside_cycle_window")
    if approval_document(plan_bundle[1])["kind"] == DAY_KIND:
        require(signed == plan_bundle[1] and signature == plan_bundle[2],
                "stage_day_grant_mismatch")
        require(p.digest(raw) not in revocation["revoked_payload_sha256"], "approval_revoked")
        require(now + timeout_ms / 1000 <= min(cycle_deadline, plan.expires_at),
                "stage_outside_cycle_window")
    else:
        issued, expires = _approval(
            context.trust.key_id, public, revocation, raw, signed, signature,
            "production-stage-approval", STAGE_DOMAIN, now, timeout_ms)
        require(plan.issued_at <= issued and expires <= min(cycle_deadline, plan.expires_at),
                "stage_outside_cycle_window")
    return p.digest(raw)
