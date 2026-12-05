"""E3 offline signed fixture protocol; no production authorization.

The trusted test harness supplies a pinned owner public key and local context.
This module has no signing function, CLI, external job intake, or network.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import fixture_worker
from .fixture_worker import FIXTURE_CODE, FixtureError, FixtureWorker, validate_fixture

DOMAIN = b"AIphaD0m/E3/fixture-approval/v1\x00"
MAX_JOB_BYTES = 4096
MAX_APPROVAL_BYTES = 2048
MAX_LEASE_SECONDS = 1800
MAX_EPOCH = 4102444800
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
IDENTITY = re.compile(r"[a-z0-9][a-z0-9-]{0,47}\Z")
TEMPLATE_ID = "e2-fixed-sleep-v1"
TEMPLATE_SHA256 = hashlib.sha256(FIXTURE_CODE.encode("ascii")).hexdigest()
JOB_FIELDS = frozenset({
    "schema_version", "job_id", "operation", "worker_id", "build_sha256",
    "policy_sha256", "template_id", "template_sha256", "input_assets",
    "parameters", "limits", "output_type",
})
APPROVAL_FIELDS = frozenset({
    "schema_version", "kind", "issuer", "key_id", "job_sha256",
    "issued_at", "expires_at",
})


class ProtocolError(ValueError):
    """Fixed failure codes, never echo untrusted input."""


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def fixture_build_sha256() -> str:
    """Hash the two reviewed source files in fixed order; not host attestation.

    The checkout and loaded code must already be trusted and immutable.
    Does not attest Python, native libraries, dependencies or host integrity.
    """
    try:
        parts = [Path(__file__).read_bytes(), Path(fixture_worker.__file__).read_bytes()]
    except OSError:
        raise ProtocolError("build_unavailable") from None
    return digest(b"AIphaD0m/E3/source-build/v1\x00" +
                  b"".join(hashlib.sha256(part).digest() for part in parts))


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError("duplicate_key")
        result[key] = value
    return result


def _nonfinite(_):
    raise ProtocolError("invalid_number")


def _object(raw, maximum, fields):
    if type(raw) is not bytes or not 1 <= len(raw) <= maximum:
        raise ProtocolError("invalid_document_size")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                           parse_constant=_nonfinite)
    except ProtocolError:
        raise
    except (ValueError, RecursionError, OverflowError):
        raise ProtocolError("invalid_json") from None
    return _closed(value, fields)


def _closed(value, fields):
    if type(value) is not dict or value.keys() != fields:
        raise ProtocolError("unknown_or_missing_field")
    return value


def _hex(value):
    return type(value) is str and HEX64.fullmatch(value) is not None


def _identity(value):
    return type(value) is str and IDENTITY.fullmatch(value) is not None


def _version(value):
    if type(value) is not int or value != 1:
        raise ProtocolError("unsupported_schema")


@dataclass(frozen=True)
class TrustedFixtureContext:
    """Configured outside the job; never construct from incoming documents.

    Digests are locally pinned expectations, not hardware attestation.
    Revocation is a trusted snapshot; use the local STOP latch for live stop.
    """
    worker_id: str
    build_sha256: str
    policy_sha256: str
    owner_public_key: bytes
    revoked_key_ids: frozenset[str] = frozenset()
    revoked_job_sha256: frozenset[str] = frozenset()

    def __post_init__(self):
        if (not _identity(self.worker_id) or not _hex(self.build_sha256)
                or not _hex(self.policy_sha256)
                or type(self.owner_public_key) is not bytes
                or len(self.owner_public_key) != 32
                or type(self.revoked_key_ids) is not frozenset
                or type(self.revoked_job_sha256) is not frozenset
                or not all(_hex(v) for v in self.revoked_key_ids | self.revoked_job_sha256)):
            raise ProtocolError("invalid_trusted_context")

    @property
    def key_id(self):
        return digest(self.owner_public_key)


@dataclass(frozen=True)
class VerifiedFixture:
    job_id: str
    duration_ms: int
    timeout_ms: int
    job_sha256: str
    approval_sha256: str
    owner_key_id: str
    issued_at: int
    expires_at: int


def parse_job(raw: bytes, context: TrustedFixtureContext):
    job = _object(raw, MAX_JOB_BYTES, JOB_FIELDS)
    _version(job["schema_version"])
    if job["operation"] != "fixture.sleep" or job["output_type"] != "fixture_receipt":
        raise ProtocolError("operation_not_allowed")
    if (job["worker_id"] != context.worker_id or job["build_sha256"] != context.build_sha256
            or job["policy_sha256"] != context.policy_sha256):
        raise ProtocolError("local_context_mismatch")
    if job["template_id"] != TEMPLATE_ID or job["template_sha256"] != TEMPLATE_SHA256:
        raise ProtocolError("template_mismatch")
    # E3 accepts no assets. The signed empty manifest prohibits even synthetic
    # file ingestion; actual asset binding/registry verification is later work.
    if type(job["input_assets"]) is not list or job["input_assets"]:
        raise ProtocolError("assets_not_allowed")
    params = _closed(job["parameters"], {"duration_ms"})
    limits = _closed(job["limits"], {"timeout_ms", "network", "provider_spend", "retries"})
    if (limits["network"] != "deny" or type(limits["provider_spend"]) is not int
            or limits["provider_spend"] != 0 or type(limits["retries"]) is not int
            or limits["retries"] != 0):
        raise ProtocolError("resource_limit_denied")
    try:
        validate_fixture(job["job_id"], params["duration_ms"], limits["timeout_ms"])
    except FixtureError:
        raise ProtocolError("invalid_fixture_parameters") from None
    return job


def verify_fixture(job_bytes: bytes, approval_bytes: bytes, signature: bytes,
                   context: TrustedFixtureContext, *, now=None) -> VerifiedFixture:
    """Verify exact detached approval bytes; job digest binds exact job bytes.

    now is a trusted test clock override, never taken from either document.
    The verifier cannot approve jobs or make production work eligible.
    """
    if type(context) is not TrustedFixtureContext:
        raise ProtocolError("invalid_trusted_context")
    if context.build_sha256 != fixture_build_sha256():
        raise ProtocolError("local_build_mismatch")
    job = parse_job(job_bytes, context)
    approval = _object(approval_bytes, MAX_APPROVAL_BYTES, APPROVAL_FIELDS)
    _version(approval["schema_version"])
    if approval["kind"] != "fixture-approval" or approval["issuer"] != "AIphaD0c":
        raise ProtocolError("invalid_issuer")
    job_sha = digest(job_bytes)
    if (approval["key_id"] != context.key_id or approval["job_sha256"] != job_sha
            or context.key_id in context.revoked_key_ids
            or job_sha in context.revoked_job_sha256):
        raise ProtocolError("approval_binding_or_revocation")
    issued, expires = approval["issued_at"], approval["expires_at"]
    if (type(issued) is not int or type(expires) is not int
            or not 0 <= issued < expires <= MAX_EPOCH
            or expires - issued > MAX_LEASE_SECONDS):
        raise ProtocolError("invalid_approval_window")
    if now is None:
        now = time.time()
    # Entire requested fixture time must fit inside the signed window.
    timeout = job["limits"]["timeout_ms"]
    if not issued <= now < expires or now + timeout / 1000 > expires:
        raise ProtocolError("approval_not_current")
    if type(signature) is not bytes or len(signature) != 64:
        raise ProtocolError("invalid_signature")
    try:
        Ed25519PublicKey.from_public_bytes(context.owner_public_key).verify(
            signature, DOMAIN + approval_bytes)
    except (InvalidSignature, ValueError):
        raise ProtocolError("invalid_signature") from None
    return VerifiedFixture(job["job_id"], job["parameters"]["duration_ms"], timeout,
                           job_sha, digest(approval_bytes), context.key_id, issued, expires)


def run_approved_fixture(worker: FixtureWorker, job_bytes: bytes, approval_bytes: bytes,
                         signature: bytes, context: TrustedFixtureContext):
    """Test-only bridge to E2. Never dispatch a general operation.

    Reverify after acquiring the worker lock and before launch; recheck the
    time window during execution and before the receipt.
    The shared E2 journal claims each job ID once, including blocked jobs.
    """
    verified = verify_fixture(job_bytes, approval_bytes, signature, context)

    def check():
        try:
            # At entry the full budget must fit; during execution check expiry
            # only (the monotonic E2 watchdog already enforces that budget).
            return verified.issued_at <= time.time() < verified.expires_at
        except (ValueError, OverflowError):
            return False

    def before_launch():
        try:
            return verify_fixture(job_bytes, approval_bytes, signature, context) == verified
        except ProtocolError:
            return False

    evidence = {"job_sha256": verified.job_sha256,
                "approval_sha256": verified.approval_sha256,
                "owner_key_id": verified.owner_key_id,
                "issued_at": verified.issued_at,
                "expires_at": verified.expires_at,
                "worker_id": context.worker_id,
                "build_sha256": context.build_sha256,
                "policy_sha256": context.policy_sha256}
    return worker._run_fixture(
        verified.job_id, verified.duration_ms, verified.timeout_ms,
        before_launch=before_launch, approval_current=check, approval_evidence=evidence)
