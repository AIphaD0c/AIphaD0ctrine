"""E2 synthetic fixture supervisor. Not a production worker or authorization boundary.

No CLI, network, renderer, imported jobs, private assets or external commands.
Only trusted developer tests call this module on a disposable private directory.
E3 must supply authenticated owner approval and E2 host isolation is still pending.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import signal
import stat
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

MAX_DURATION_MS = 5000
MAX_TIMEOUT_MS = 5000
RUN_LEASE_SECONDS = 1800
POLL_SECONDS = 0.02
MAX_RECORD_BYTES = 16384
JOB_ID = re.compile(r"[a-f0-9]{32}\Z")
TERMINAL = {"BLOCKED", "CANCELLED", "FAILED", "FIXTURE_COMPLETE"}
ACTIVE = {"QUEUED", "RUNNING"}
FIXTURE_CODE = "import sys,time; time.sleep(int(sys.argv[1])/1000)"
POLICY = "E2-fixture-v0.1"


class FixtureError(RuntimeError):
    pass


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def validate_fixture(job_id, duration_ms, timeout_ms):
    if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
        raise FixtureError("invalid_job_id")
    for value, maximum in ((duration_ms, MAX_DURATION_MS), (timeout_ms, MAX_TIMEOUT_MS)):
        if type(value) is not int or not 1 <= value <= maximum:
            raise FixtureError("invalid_fixture_limit")


class FixtureWorker:
    """Single-job, same-UID test harness; trusted caller supplies a private root.

    Directory-relative operations pin the opened root. No untrusted paths
    enter the API. Same-UID malicious code is explicitly outside this boundary.
    """

    def __init__(self, root: Path):
        self.fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(self.fd)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise FixtureError("root_not_private")
        except BaseException:
            os.close(self.fd)
            raise

    def close(self):
        os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _read(self, name):
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
                raise FixtureError("unsafe_state_file")
            raw = handle.read(MAX_RECORD_BYTES + 1)
            if len(raw) > MAX_RECORD_BYTES:
                raise FixtureError("state_too_large")
            return raw, info.st_mtime

    def _write(self, name, data):
        if len(data) > MAX_RECORD_BYTES:
            raise FixtureError("state_too_large")
        temp = ".tmp-" + uuid.uuid4().hex
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=self.fd)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, name, src_dir_fd=self.fd, dst_dir_fd=self.fd)
            os.fsync(self.fd)
        finally:
            try:
                os.unlink(temp, dir_fd=self.fd)
            except FileNotFoundError:
                pass

    def _present(self, name):
        try:
            os.stat(name, dir_fd=self.fd, follow_symlinks=False)
            return True
        except FileNotFoundError:
            return False

    def set_fixture_control(self, value):
        """Trusted test harness only; same-UID simulation, not owner auth."""
        if value not in ("RUN", "STOP"):
            raise FixtureError("invalid_control")
        if value == "RUN" and self._present("recovery-required"):
            raise FixtureError("manual_recovery_required")
        self._write("control", value.encode("ascii"))

    def _running_allowed(self):
        try:
            if self._present("recovery-required"):
                return False
            raw, updated = self._read("control")
            return raw == b"RUN" and 0 <= time.time() - updated <= RUN_LEASE_SECONDS
        except (OSError, FixtureError):
            return False

    def _lock(self):
        fd = os.open("worker.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                     0o600, dir_fd=self.fd)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
                raise FixtureError("unsafe_lock")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise FixtureError("worker_busy") from None
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _latch_recovery(self):
        self._write("recovery-required", b"manual review required")
        self._write("control", b"STOP")

    def _record(self, name, record, state, reason):
        record["state"] = state
        record["events"].append({"at": utc_now(), "actor": "fixture-supervisor",
                                 "state": state, "reason": reason})
        self._write(name, json.dumps(record, sort_keys=True).encode("utf-8"))

    def _recover(self):
        """Never resume an interrupted task or trust a PID from a journal."""
        for name in os.listdir(self.fd):
            if not name.startswith("job-"):
                continue
            try:
                if not re.fullmatch(r"job-[a-f0-9]{32}\.json", name):
                    raise FixtureError("invalid_journal_name")
                record = json.loads(self._read(name)[0])
                if (not isinstance(record, dict) or record.get("job_id") != name[4:-5]
                        or not isinstance(record.get("events"), list)):
                    raise FixtureError("invalid_journal")
                state = record.get("state")
                if state in ACTIVE:
                    self._latch_recovery()
                    self._record(name, record, "FAILED", "interrupted_manual_recovery")
                elif state not in TERMINAL:
                    raise FixtureError("unknown_journal_state")
            except (OSError, ValueError, TypeError, FixtureError):
                self._latch_recovery()
                raise FixtureError("journal_recovery_required") from None

    @staticmethod
    def _terminate(child):
        # The fixed fixture does not spawn descendants. Signal the group anyway.
        if child.poll() is not None:
            return
        try:
            os.killpg(child.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            child.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait(timeout=1)

    def run_fixture(self, job_id, duration_ms, timeout_ms):
        """Legacy E2 fixture tests only; not an authenticated job entry point."""
        return self._run_fixture(job_id, duration_ms, timeout_ms)

    def _run_fixture(self, job_id, duration_ms, timeout_ms, *,
                     before_launch=None, approval_current=None, approval_evidence=None):
        """Shared test harness. E3 passes trusted verification callbacks."""
        if not (before_launch is None and approval_current is None and approval_evidence is None):
            if not (callable(before_launch) and callable(approval_current)
                    and type(approval_evidence) is dict):
                raise FixtureError("incomplete_fixture_approval")
        validate_fixture(job_id, duration_ms, timeout_ms)
        lock = self._lock()
        child = None
        name = "job-" + job_id + ".json"
        try:
            self._recover()
            if self._present(name):
                raise FixtureError("job_replay")
            if before_launch is not None and not before_launch():
                raise FixtureError("fixture_approval_not_current")
            digest = sha256(json.dumps([job_id, duration_ms, timeout_ms],
                                       separators=(",", ":")).encode()).hexdigest()
            record = {"job_id": job_id, "fixture_digest": digest, "policy": POLICY,
                      "events": [], "exit_code": None}
            if approval_evidence is not None:
                record["signed_fixture_approval"] = dict(approval_evidence)
            self._record(name, record, "QUEUED", "synthetic_fixture_only")
            if not self._running_allowed():
                self._record(name, record, "BLOCKED", "stop_or_invalid_control")
                return record
            self._record(name, record, "RUNNING", "fixed_child")
            try:
                # The only variable child argument is a validated bounded integer.
                # No shell, inherited secrets, arbitrary path or user script.
                if not self._running_allowed():
                    self._record(name, record, "CANCELLED", "stop_before_dispatch")
                    return record
                if before_launch is not None and not before_launch():
                    self._record(name, record, "CANCELLED", "approval_before_dispatch")
                    return record
                deadline = time.monotonic() + timeout_ms / 1000
                child = subprocess.Popen(
                    [sys.executable, "-I", "-S", "-c", FIXTURE_CODE, str(duration_ms)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, env={}, cwd="/",
                    start_new_session=True, close_fds=True,
                )
                while True:
                    if not self._running_allowed():
                        state, reason = "CANCELLED", "stop_during_fixture"
                        break
                    if approval_current is not None and not approval_current():
                        state, reason = "CANCELLED", "approval_expired_during_fixture"
                        break
                    if time.monotonic() >= deadline:
                        state, reason = "FAILED", "timeout"
                        break
                    if child.poll() is not None:
                        state = "FIXTURE_COMPLETE" if child.returncode == 0 else "FAILED"
                        reason = "child_exit"
                        break
                    time.sleep(POLL_SECONDS)
                self._terminate(child)
                record["exit_code"] = child.returncode
                if state == "FIXTURE_COMPLETE" and not self._running_allowed():
                    state, reason = "CANCELLED", "stop_before_receipt"
                if state == "FIXTURE_COMPLETE" and approval_current is not None and not approval_current():
                    state, reason = "CANCELLED", "approval_expired_before_receipt"
                self._record(name, record, state, reason)
                return record
            except BaseException:
                try:
                    if child is not None:
                        self._terminate(child)
                finally:
                    self._latch_recovery()
                    self._record(name, record, "FAILED", "supervisor_exception")
                raise
        finally:
            os.close(lock)
