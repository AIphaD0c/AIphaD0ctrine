"""Owner-host admission and process lifecycle for one verified F7 stage."""
from __future__ import annotations

import fcntl
import hmac
import os
import signal
import stat
import subprocess
import time
from pathlib import Path

from . import job_protocol as p
from . import production_verifier as verifier
from .production_driver import Journal, MAX_RECEIPT_BYTES, ProductionDriver, verified_receipt

LEASE_FIELDS = {"mode", "plan_sha256", "stage", "job_id", "stage_sha256",
                "stage_approval_sha256", "expires_at"}
POLL_SECONDS = 0.1


class SupervisorError(p.ProtocolError):
    pass


def require(condition, reason):
    if not condition:
        raise SupervisorError(reason)


def read_run_lease(stop_directory):
    try:
        raw = verifier.owner_record(stop_directory, "control.json")
        lease = p._object(raw, verifier.MAX_TRUST_BYTES, LEASE_FIELDS)
    except p.ProtocolError:
        raise SupervisorError("local_stop") from None
    require(lease["mode"] == "RUN" and lease["stage"] == "E4"
            and verifier.identifier(lease["job_id"])
            and all(p._hex(lease[field]) for field in ("plan_sha256", "stage_sha256",
                                                       "stage_approval_sha256"))
            and verifier.integer(lease["expires_at"], 1, p.MAX_EPOCH)
            and time.time() < lease["expires_at"], "local_stop")
    return raw, lease


def require_dispatch(stop_directory, policy):
    raw, lease = read_run_lease(stop_directory)
    envelope = policy.get("local_production", {})
    require(envelope.get("dispatch_enabled") is True
            and verifier.OPERATION in policy.get("capabilities", {}).get("local_worker", ()),
            "d2_dispatch_disabled")
    return raw, lease


def state_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        os.close(fd)
        raise SupervisorError("unsafe_supervisor_state")
    return fd


def claim_stage(directory_fd, job_id, stage_sha):
    try:
        fd = os.open(f"claimed-{job_id}", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory_fd)
    except FileExistsError:
        raise SupervisorError("production_stage_already_claimed") from None
    with os.fdopen(fd, "w", encoding="ascii") as output:
        output.write(stage_sha + "\n")
        output.flush()
        os.fsync(output.fileno())
    os.fsync(directory_fd)


def stop_process_group(child):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(child.pid, sig)
        except ProcessLookupError:
            break
        if sig == signal.SIGTERM:
            try:
                child.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
    child.wait(timeout=5)


def supervise_process(child, check):
    try:
        while True:
            check()
            result = child.poll()
            if result is not None:
                require(result == 0, "production_backend_failed")
                return
            time.sleep(POLL_SECONDS)
    finally:
        # A detached descendant may outlive its group leader; the production
        # backend also needs external containment as required by D2.
        stop_process_group(child)


class ProductionSupervisor:
    """Trusted host wiring; requests contain signed data and no executable."""

    def __init__(self, *, stop_directory, state_path, policy, context, backend=None, driver_directory=None):
        self.stop_directory = Path(stop_directory)
        self.state_path = Path(state_path)
        self.policy = policy
        self.context = context
        self.backend = backend
        self.driver_directory = driver_directory

    def run_stage(self, plan_bundle, stage_bundle):
        # The STOP gate precedes request parsing, locks, claims and tool access.
        lease_bytes, lease = require_dispatch(self.stop_directory, self.policy)
        require(hmac.compare_digest(lease["plan_sha256"], p.digest(plan_bundle[0])),
                "production_lease_plan_mismatch")
        stage_doc = p._object(stage_bundle[0], p.MAX_JOB_BYTES, verifier.STAGE_FIELDS)
        require(stage_doc["stage"] == lease["stage"] and stage_doc["job_id"] == lease["job_id"]
                and hmac.compare_digest(lease["stage_sha256"], p.digest(stage_bundle[0]))
                and hmac.compare_digest(lease["stage_approval_sha256"], p.digest(stage_bundle[1])),
                "production_lease_stage_mismatch")
        backend = self.backend
        if backend is None and self.driver_directory is not None:
            backend = ProductionDriver.from_config(self.driver_directory)
        require(backend is not None, "production_backend_unavailable")
        require(self.context.envelope == self.policy["local_production"], "production_policy_mismatch")
        require(backend.toolchain_sha256 == self.context.toolchain_sha256,
                "production_toolchain_pin_mismatch")
        fd = state_directory(self.state_path)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SupervisorError("production_cycle_busy") from None
            return self._run_locked(fd, plan_bundle, stage_bundle, lease_bytes, lease, backend)
        finally:
            os.close(fd)

    def _run_locked(self, fd, plan_bundle, stage_bundle, initial_lease, lease, backend):
        journal = Journal(fd)
        record = journal.load()
        plan_sha = p.digest(plan_bundle[0])
        lease_sha = p.digest(initial_lease)
        plan = p._object(plan_bundle[0], p.MAX_JOB_BYTES, verifier.PLAN_FIELDS)
        if record is not None and record["state"] == "running":
            journal.save(dict(record, state="quarantined"))
            raise SupervisorError("production_cycle_interrupted")
        new_cycle = record is None or (
            record["state"] in ("complete", "quarantined") and record["cycle_id"] != plan["cycle_id"]
        )
        if new_cycle:
            verified = verifier.verify_plan(*plan_bundle, self.context)
            record = {
                "cycle_id": verified.cycle_id, "plan_sha256": plan_sha, "lease_sha256": lease_sha,
                "deadline": min(int(time.time() + plan["limits"]["timeout_ms"] / 1000),
                                verified.expires_at),
                "state": "ready", "receipts": [],
            }
        require(record["state"] == "ready" and record["plan_sha256"] == plan_sha
                and record["lease_sha256"] == lease_sha, "production_cycle_not_ready")
        index = len(record["receipts"])
        require(index < len(verifier.STAGES), "production_cycle_complete")
        expected_stage = verifier.STAGES[index]
        require(expected_stage == lease["stage"], "production_lease_stage_mismatch")
        predecessor = record["receipts"][-1] if index else None
        cycle_deadline = record["deadline"]
        stage_sha = verifier.verify_stage(
            *stage_bundle, self.context, plan_bundle=plan_bundle, expected_stage=expected_stage,
            predecessor_receipt_sha256=predecessor, cycle_deadline=cycle_deadline,
        )
        stage = plan["stages"][index]
        approval = p._object(stage_bundle[1], p.MAX_APPROVAL_BYTES, p.APPROVAL_FIELDS)
        require(time.time() + stage["timeout_ms"] / 1000 <= lease["expires_at"]
                <= approval["expires_at"], "production_lease_window_mismatch")
        deadline = min(cycle_deadline, lease["expires_at"])
        monotonic_deadline = time.monotonic() + stage["timeout_ms"] / 1000
        covered_digests = (
            (p.digest(plan_bundle[0]), p.digest(stage_bundle[0])),
            (p.digest(plan_bundle[1]), p.digest(stage_bundle[1])),
        )

        def check():
            raw, _ = require_dispatch(self.stop_directory, self.policy)
            require(hmac.compare_digest(raw, initial_lease), "production_lease_replaced")
            now = time.time()
            require(now < deadline and time.monotonic() < monotonic_deadline, "production_deadline")
            revocation = self.context.trust.revocation(now)
            for field, values in zip(("revoked_payload_sha256", "revoked_approval_sha256"),
                                     covered_digests):
                require(not any(item in revocation[field] for item in values), "approval_revoked")

        check()
        if new_cycle:
            if self.context.envelope.get("first_run_only") is True:
                # A crash or failure consumes the one-time authorization.
                claim_stage(fd, "first-f7-production", plan_sha)
            claim_stage(fd, "cycle-" + record["cycle_id"], plan_sha)
        claim_stage(fd, stage["job_id"], stage_sha)
        journal.save(dict(record, state="running"))
        try:
            with backend.launch(expected_stage, plan_bundle, stage_bundle, check) as (child, receipt):
                def monitor():
                    check()
                    require(os.fstat(receipt.fileno()).st_size <= MAX_RECEIPT_BYTES,
                            "production_runner_receipt_too_large")

                supervise_process(child, monitor)
                receipt_sha = verified_receipt(receipt, expected_stage, stage["job_id"], stage_sha)
            check()
            record["receipts"].append(receipt_sha)
            record["state"] = "complete" if len(record["receipts"]) == len(verifier.STAGES) else "ready"
            journal.save(record)
            return receipt_sha
        except BaseException:
            journal.save(dict(record, state="quarantined"))
            raise
