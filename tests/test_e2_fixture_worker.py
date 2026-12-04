"""E2 synthetic fixtures: no Mac, renderer, external media or network required."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "AIphaD0m/src"))
from aiphad0m.fixture_worker import FixtureError, FixtureWorker, validate_fixture


class FixtureWorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.root.chmod(0o700)

    def job(self):
        return uuid.uuid4().hex

    def record(self, job):
        return json.loads((self.root / ("job-" + job + ".json")).read_text())

    def test_closed_fixture_contract(self):
        for args in (("../escape", 1, 1), ("x" * 32, 1, 1),
                     (self.job(), True, 1), (self.job(), 1, False),
                     (self.job(), 0, 1), (self.job(), 1, 5001),
                     (self.job(), "1", 1), (self.job(), 5001, 1)):
            with self.subTest(args=args), self.assertRaises(FixtureError):
                validate_fixture(*args)

    def test_missing_and_invalid_control_fail_closed(self):
        with FixtureWorker(self.root) as worker:
            with mock.patch("aiphad0m.fixture_worker.subprocess.Popen") as launch:
                for value in (None, b"", b"run", b"RUN\n", b"STOP", b"unknown"):
                    if value is not None:
                        worker._write("control", value)
                    result = worker.run_fixture(self.job(), 20, 1000)
                    self.assertEqual(result["state"], "BLOCKED")
                launch.assert_not_called()

    def test_run_stop_run_and_replay(self):
        with FixtureWorker(self.root) as worker:
            worker.set_fixture_control("RUN")
            job = self.job()
            result = worker.run_fixture(job, 20, 2000)
            self.assertEqual(result["state"], "FIXTURE_COMPLETE")
            self.assertEqual([x["state"] for x in result["events"]],
                             ["QUEUED", "RUNNING", "FIXTURE_COMPLETE"])
            self.assertEqual(result, self.record(job))
            with self.assertRaisesRegex(FixtureError, "job_replay"):
                worker.run_fixture(job, 20, 2000)
            worker.set_fixture_control("STOP")
        with FixtureWorker(self.root) as restarted:
            blocked = self.job()
            self.assertEqual(restarted.run_fixture(blocked, 20, 2000)["state"], "BLOCKED")
            restarted.set_fixture_control("RUN")
            with self.assertRaisesRegex(FixtureError, "job_replay"):
                restarted.run_fixture(blocked, 20, 2000)
            self.assertEqual(restarted.run_fixture(self.job(), 20, 2000)["state"],
                             "FIXTURE_COMPLETE")

    def test_stale_and_future_run_fail_closed(self):
        with FixtureWorker(self.root) as worker:
            worker.set_fixture_control("RUN")
            for offset in (-1900, 60):
                now = time.time() + offset
                os.utime(self.root / "control", (now, now))
                with mock.patch("aiphad0m.fixture_worker.subprocess.Popen") as launch:
                    self.assertEqual(worker.run_fixture(self.job(), 20, 2000)["state"], "BLOCKED")
                    launch.assert_not_called()

    def test_timeout_terminates_child(self):
        with FixtureWorker(self.root) as worker:
            worker.set_fixture_control("RUN")
            start = time.monotonic()
            result = worker.run_fixture(self.job(), 4000, 150)
            self.assertEqual(result["state"], "FAILED")
            self.assertEqual(result["events"][-1]["reason"], "timeout")
            self.assertIsNotNone(result["exit_code"])
            self.assertLess(time.monotonic() - start, 3)

    def test_stop_during_execution_and_concurrency(self):
        with FixtureWorker(self.root) as worker, FixtureWorker(self.root) as controller:
            controller.set_fixture_control("RUN")
            job = self.job()
            results = []
            errors = []

            def execute():
                try:
                    results.append(worker.run_fixture(job, 4000, 5000))
                except BaseException as exc:
                    errors.append(exc)

            import subprocess
            launched = threading.Event()
            children = []
            original = subprocess.Popen

            def launch(*args, **kwargs):
                child = original(*args, **kwargs)
                children.append(child)
                launched.set()
                return child

            with mock.patch("aiphad0m.fixture_worker.subprocess.Popen", side_effect=launch):
                thread = threading.Thread(target=execute)
                thread.start()
                try:
                    self.assertTrue(launched.wait(2), "fixed child did not launch")
                    self.assertEqual(self.record(job)["state"], "RUNNING")
                    with self.assertRaisesRegex(FixtureError, "worker_busy"):
                        controller.run_fixture(self.job(), 20, 2000)
                finally:
                    stopped = time.monotonic()
                    controller.set_fixture_control("STOP")
                    thread.join(6)
            self.assertFalse(thread.is_alive())
            self.assertFalse(errors)
            self.assertEqual(results[0]["state"], "CANCELLED")
            self.assertEqual(results[0]["events"][-1]["reason"], "stop_during_fixture")
            self.assertIsNotNone(children[0].poll())
            self.assertLess(time.monotonic() - stopped, 3)

    def test_interrupted_journal_requires_manual_recovery(self):
        with FixtureWorker(self.root) as worker:
            worker.set_fixture_control("RUN")
            interrupted = self.job()
            worker._write("job-" + interrupted + ".json",
                          json.dumps({"job_id": interrupted, "state": "RUNNING",
                                      "events": []}).encode())
        with FixtureWorker(self.root) as restarted:
            self.assertEqual(restarted.run_fixture(self.job(), 20, 2000)["state"], "BLOCKED")
            self.assertEqual(self.record(interrupted)["state"], "FAILED")
            self.assertEqual((self.root / "control").read_bytes(), b"STOP")
            with self.assertRaisesRegex(FixtureError, "manual_recovery_required"):
                restarted.set_fixture_control("RUN")

    def test_corrupt_journal_requires_manual_recovery(self):
        with FixtureWorker(self.root) as worker:
            worker.set_fixture_control("RUN")
            worker._write("job-" + self.job() + ".json", b"{bad")
            with self.assertRaisesRegex(FixtureError, "journal_recovery_required"):
                worker.run_fixture(self.job(), 20, 2000)
            self.assertTrue((self.root / "recovery-required").is_file())
            with self.assertRaisesRegex(FixtureError, "manual_recovery_required"):
                worker.set_fixture_control("RUN")

    def test_symlink_control_and_root_rejected(self):
        with tempfile.TemporaryDirectory() as external:
            target = Path(external) / "control"
            target.write_bytes(b"RUN")
            target.chmod(0o600)
            (self.root / "control").symlink_to(target)
            with FixtureWorker(self.root) as worker:
                with mock.patch("aiphad0m.fixture_worker.subprocess.Popen") as launch:
                    self.assertEqual(worker.run_fixture(self.job(), 20, 2000)["state"], "BLOCKED")
                    launch.assert_not_called()
            self.assertEqual(target.read_bytes(), b"RUN")
            link = Path(external) / "linked-root"
            link.symlink_to(self.root, target_is_directory=True)
            with self.assertRaises(OSError):
                FixtureWorker(link)

    def test_insecure_root_or_control_rejected(self):
        self.root.chmod(0o755)
        with self.assertRaisesRegex(FixtureError, "root_not_private"):
            FixtureWorker(self.root)
        self.root.chmod(0o700)
        with FixtureWorker(self.root) as worker:
            worker.set_fixture_control("RUN")
            (self.root / "control").chmod(0o644)
            self.assertEqual(worker.run_fixture(self.job(), 20, 2000)["state"], "BLOCKED")

    def test_fixed_child_no_inherited_environment_or_shell(self):
        import subprocess
        with FixtureWorker(self.root) as worker:
            worker.set_fixture_control("RUN")
            original = subprocess.Popen
            with mock.patch("aiphad0m.fixture_worker.subprocess.Popen", wraps=original) as launch:
                self.assertEqual(worker.run_fixture(self.job(), 20, 2000)["state"], "FIXTURE_COMPLETE")
                args, kwargs = launch.call_args
                self.assertEqual(args[0][0:4], [sys.executable, "-I", "-S", "-c"])
                self.assertEqual(args[0][-1], "20")
                self.assertEqual(kwargs["env"], {})
                self.assertFalse(kwargs.get("shell", False))
                self.assertTrue(kwargs["start_new_session"])


if __name__ == "__main__":
    unittest.main()
