"""Owner-host admission and process lifecycle for one verified F7 stage."""
from __future__ import annotations

import fcntl
import hmac
import json
import os
import signal
import stat
import subprocess
import time
from pathlib import Path

from . import job_protocol as p
from . import production_verifier as verifier

LEASE_FIELDS = {"mode", "plan_sha256", "expires_at"}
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
    require(lease["mode"] == "RUN" and p._hex(lease["plan_sha256"])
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

    def __init__(self, *, stop_directory, state_path, policy, context, backend=None):
        self.stop_directory = Path(stop_directory)
        self.state_path = Path(state_path)
        self.policy = policy
        self.context = context
        self.backend = backend

    def run_stage(self, plan_bundle, stage_bundle, *, expected_stage,
                  predecessor_receipt_sha256, cycle_deadline):
        # The STOP gate precedes request parsing, locks, claims and tool access.
        lease_bytes, lease = require_dispatch(self.stop_directory, self.policy)
        require(self.backend is not None, "production_backend_unavailable")
        require(hmac.compare_digest(lease["plan_sha256"], p.digest(plan_bundle[0])),
                "production_lease_plan_mismatch")
        require(self.context.envelope == self.policy["local_production"], "production_policy_mismatch")
        fd = state_directory(self.state_path)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SupervisorError("production_cycle_busy") from None
            self._run_locked(fd, plan_bundle, stage_bundle, expected_stage,
                             predecessor_receipt_sha256, cycle_deadline, lease_bytes, lease)
        finally:
            os.close(fd)

    def _run_locked(self, fd, plan_bundle, stage_bundle, expected_stage,
                    predecessor, cycle_deadline, initial_lease, lease):
        stage_sha = verifier.verify_stage(
            *stage_bundle, self.context, plan_bundle=plan_bundle, expected_stage=expected_stage,
            predecessor_receipt_sha256=predecessor, cycle_deadline=cycle_deadline,
        )
        plan = p._object(plan_bundle[0], p.MAX_JOB_BYTES, verifier.PLAN_FIELDS)
        stage = plan["stages"][verifier.STAGES.index(expected_stage)]
        approval = p._object(stage_bundle[1], p.MAX_APPROVAL_BYTES, p.APPROVAL_FIELDS)
        deadline = min(cycle_deadline, approval["expires_at"], lease["expires_at"])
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
        claim_stage(fd, stage["job_id"], stage_sha)
        check()
        # Owner-reviewed backend supplies fixed argv from its pinned installation.
        # Neither the production plan nor the stage approval supplies commands.
        child = subprocess.Popen(self.backend.argv_for(expected_stage),
                                 stdin=subprocess.DEVNULL, env={}, start_new_session=True)
        supervise_process(child, check)
