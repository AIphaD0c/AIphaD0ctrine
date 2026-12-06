"""Owner-host journal and fixed executable handoff for a production stage."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import stat
from contextlib import contextmanager
from pathlib import Path
import subprocess
import tempfile

from . import job_protocol as p
from . import production_verifier as verifier

MAX_RECEIPT_BYTES = 4096
MAX_JOURNAL_BYTES = 16_384


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


class Journal:
    """Only the host supervisor writes this file while holding its state lock."""

    fields = {"cycle_id", "plan_sha256", "deadline", "lease_sha256", "state", "receipts"}

    def __init__(self, directory_fd):
        self.fd = directory_fd

    def load(self):
        try:
            fd = os.open("cycle.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
                raise p.ProtocolError("unsafe_production_journal")
            raw = stream.read(MAX_JOURNAL_BYTES + 1)
            try:
                value = p._object(raw, MAX_JOURNAL_BYTES, self.fields)
            except p.ProtocolError as exc:
                if str(exc) != "unknown_or_missing_field":
                    raise
                value = p._object(raw, MAX_JOURNAL_BYTES, self.fields | {"continuation"})
        if "continuation" in value:
            binding = p._closed(value["continuation"],
                                {"prior_plan_sha256", "e4_receipt_sha256", "grant_sha256"})
            if not all(p._hex(item) for item in binding.values()):
                raise p.ProtocolError("invalid_production_journal")
        if (value["state"] not in ("ready", "running", "quarantined", "complete")
                or type(value["receipts"]) is not list or len(value["receipts"]) > 3
                or not all(p._hex(receipt) for receipt in value["receipts"])
                or not p._hex(value["plan_sha256"]) or not p._hex(value["lease_sha256"])
                or type(value["deadline"]) is not int):
            raise p.ProtocolError("invalid_production_journal")
        return value

    def save(self, value):
        name = ".cycle-" + secrets.token_hex(16)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=self.fd)
        replaced = False
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(encode(value))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, "cycle.json", src_dir_fd=self.fd, dst_dir_fd=self.fd)
            replaced = True
            os.fsync(self.fd)
        finally:
            if not replaced:
                os.unlink(name, dir_fd=self.fd)


class ProductionDriver:
    """Launch a separately reviewed, hash-pinned isolation runner."""

    @classmethod
    def from_config(cls, directory):
        raw = verifier.owner_record(directory, "production-toolchain.json")
        data = p._object(raw, verifier.MAX_TRUST_BYTES,
                         {"schema_version", "runner", "runner_sha256"})
        p._version(data["schema_version"])
        if type(data["runner"]) is not str:
            raise p.ProtocolError("invalid_production_runner_pin")
        return cls(data["runner"], data["runner_sha256"], p.digest(raw))

    def __init__(self, runner, sha256, toolchain_sha256):
        self.runner = Path(runner)
        self.sha256 = sha256
        self.toolchain_sha256 = toolchain_sha256

    def check_runner(self):
        if not self.runner.is_absolute() or not p._hex(self.sha256):
            raise p.ProtocolError("invalid_production_runner_pin")
        parent = self.runner.parent.lstat()
        if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid()
                or stat.S_IMODE(parent.st_mode) != 0o700):
            raise p.ProtocolError("unsafe_production_runner_directory")
        fd = os.open(self.runner, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) not in (0o500, 0o700) or info.st_nlink != 1):
                raise p.ProtocolError("unsafe_production_runner")
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != self.sha256:
            raise p.ProtocolError("production_runner_digest_mismatch")

    @contextmanager
    def launch(self, stage, plan_bundle, stage_bundle, before_spawn):
        self.check_runner()
        with tempfile.TemporaryFile() as request, tempfile.TemporaryFile() as receipt:
            request.write(encode({
                "stage": stage,
                "plan_bundle_hex": [part.hex() for part in plan_bundle],
                "stage_bundle_hex": [part.hex() for part in stage_bundle],
            }))
            request.seek(0)
            before_spawn()
            child = subprocess.Popen([str(self.runner)], stdin=request, stdout=receipt,
                                     stderr=subprocess.DEVNULL, env={}, start_new_session=True)
            yield child, receipt


def verified_receipt(stream, stage, job_id, stage_sha):
    stream.seek(0)
    value = p._object(stream.read(MAX_RECEIPT_BYTES + 1), MAX_RECEIPT_BYTES,
                      {"schema_version", "stage", "job_id", "result_sha256"})
    p._version(value["schema_version"])
    if value["stage"] != stage or value["job_id"] != job_id or not p._hex(value["result_sha256"]):
        raise p.ProtocolError("invalid_production_runner_receipt")
    return p.digest(encode({**value, "stage_sha256": stage_sha}))
