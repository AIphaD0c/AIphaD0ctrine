import dataclasses
import json
import subprocess
import sys
import time
import unittest
from contextlib import contextmanager
from unittest import mock

import test_production_verifier as samples
from aiphad0m import production_supervisor as s


class Backend:
    toolchain_sha256 = "c" * 64

    @contextmanager
    def launch(self, name, plan, stage, before_spawn):
        import tempfile
        before_spawn()
        with tempfile.TemporaryFile() as output:
            value = json.loads(stage[0])
            data = samples.raw({"schema_version": 1, "stage": name,
                                "job_id": value["job_id"], "result_sha256": "f" * 64})
            child = subprocess.Popen(
                [sys.executable, "-I", "-S", "-c", "import sys; sys.stdout.buffer.write(" + repr(data) + ")"],
                stdout=output, start_new_session=True,
            )
            yield child, output


class ProductionSupervisorTests(unittest.TestCase):
    def setUp(self):
        self.case = samples.ProductionVerifierTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.now = int(time.time())
        self.case.update_revocation(checked_at=self.case.now - 1, expires_at=self.case.now + 300)
        self.case.plan["limits"]["timeout_ms"] = 20_000
        self.plan = self.case.sign(self.case.plan)
        self.stage = self.case.sign({
            "schema_version": 1, "stage": "E4", "cycle_id": self.case.plan["cycle_id"],
            "job_id": self.case.plan["stages"][0]["job_id"],
            "plan_sha256": s.p.digest(self.plan[0]), "predecessor_receipt_sha256": None,
        }, "production-stage-approval", s.verifier.STAGE_DOMAIN, expires=self.case.now + 15)
        self.policy = {"local_production": self.case.context.envelope,
                       "capabilities": {"local_worker": []}}
        self.gate = s.ProductionSupervisor(
            stop_directory=self.case.root, state_path=self.case.root, policy=self.policy,
            context=self.case.context, backend=Backend(),
        )

    def control(self, mode):
        value = {"mode": mode}
        if mode == "RUN":
            value.update(plan_sha256=s.p.digest(self.plan[0]), expires_at=self.case.now + 60)
        self.case.write("control.json", value)

    def call(self, bundle=None):
        return self.gate.run_stage(self.plan, bundle or self.stage)

    def test_stop_and_d2_deny_before_verification_or_launch(self):
        with mock.patch.object(s.verifier, "verify_stage") as verify, mock.patch.object(s.subprocess, "Popen") as launch:
            for mode, reason in ((None, "local_stop"), ("STOP", "local_stop"), ("RUN", "d2_dispatch_disabled")):
                if mode:
                    self.control(mode)
                with self.subTest(mode=mode), self.assertRaisesRegex(s.SupervisorError, reason):
                    self.call()
            verify.assert_not_called()
            launch.assert_not_called()
            self.assertEqual(list(self.case.root.glob("claimed-*")), [])

    def enable_only_in_test(self):
        self.control("RUN")
        envelope = {**self.case.context.envelope, "dispatch_enabled": True}
        self.gate.context = dataclasses.replace(self.case.context, envelope=envelope)
        self.gate.policy = {"local_production": envelope,
                            "capabilities": {"local_worker": [s.verifier.OPERATION]}}

    def test_invalid_signature_never_starts_backend(self):
        self.enable_only_in_test()
        with mock.patch.object(s.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(s.p.ProtocolError, "invalid_signature"):
                self.call((*self.stage[:2], b"\0" * 64))
            launch.assert_not_called()

    def test_stop_terminates_running_child_and_claim_blocks_replay(self):
        self.enable_only_in_test()
        real_launch = subprocess.Popen
        children = []

        def start_then_stop(*args, **kwargs):
            result = real_launch(*args, **kwargs)
            children.append(result)
            self.control("STOP")
            return result

        with mock.patch.object(s.subprocess, "Popen", side_effect=start_then_stop):
            with self.assertRaisesRegex(s.SupervisorError, "local_stop"):
                self.call()
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll())
        self.control("RUN")
        with mock.patch.object(s.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(s.SupervisorError, "production_cycle_not_ready"):
                self.call()
            launch.assert_not_called()

    def test_first_run_slot_cannot_authorize_another_cycle_after_failure(self):
        self.enable_only_in_test()
        with mock.patch.object(self.gate.backend, "launch", side_effect=OSError("test failure")):
            with self.assertRaises(OSError):
                self.call()

        self.case.plan["cycle_id"] = "9" * 32
        self.case.plan["stages"][0]["job_id"] = "8" * 32
        self.plan = self.case.sign(self.case.plan)
        self.control("RUN")
        stage = json.loads(self.stage[0])
        stage.update(cycle_id="9" * 32, job_id="8" * 32, plan_sha256=s.p.digest(self.plan[0]))
        bundle = self.case.sign(stage, "production-stage-approval", s.verifier.STAGE_DOMAIN,
                                expires=self.case.now + 15)
        with mock.patch.object(self.gate.backend, "launch") as launch:
            with self.assertRaisesRegex(s.SupervisorError, "production_stage_already_claimed"):
                self.call(bundle)
            launch.assert_not_called()

    def test_journal_binds_next_stage_and_survives_restart(self):
        self.enable_only_in_test()
        prior = self.call()
        journal = self.case.root / "cycle.json"
        self.assertEqual(json.loads(journal.read_bytes())["receipts"], [prior])
        new_gate = s.ProductionSupervisor(stop_directory=self.case.root, state_path=self.case.root,
                                         policy=self.gate.policy, context=self.gate.context, backend=Backend())
        stage = {"schema_version": 1, "stage": "E5", "cycle_id": self.case.plan["cycle_id"],
                 "job_id": self.case.plan["stages"][1]["job_id"],
                 "plan_sha256": s.p.digest(self.plan[0]), "predecessor_receipt_sha256": "0" * 64}
        def signed():
            return self.case.sign(stage, "production-stage-approval", s.verifier.STAGE_DOMAIN,
                                  expires=self.case.now + 15)
        with self.assertRaisesRegex(s.p.ProtocolError, "production_stage_binding_mismatch"):
            new_gate.run_stage(self.plan, signed())
        stage["predecessor_receipt_sha256"] = prior
        second = new_gate.run_stage(self.plan, signed())
        self.assertEqual(json.loads(journal.read_bytes())["receipts"], [prior, second])

    def test_hash_pinned_driver_is_connected_and_cannot_be_substituted(self):
        self.enable_only_in_test()
        runner = self.case.root / "runner"
        receipt = samples.raw({
            "schema_version": 1, "stage": "E4", "job_id": self.case.plan["stages"][0]["job_id"],
            "result_sha256": "f" * 64,
        }).decode()
        runner.write_text(f"#!/bin/sh\nread -r request_line\ntest -n \"$request_line\" || exit 3\nprintf '%s' '{receipt}'\n")
        runner.chmod(0o500)
        config = self.case.write("production-toolchain.json", {
            "schema_version": 1, "runner": str(runner),
            "runner_sha256": s.p.digest(runner.read_bytes()),
        })
        digest = s.p.digest(config.read_bytes())
        self.gate.context = dataclasses.replace(self.gate.context, toolchain_sha256=digest)
        self.case.plan["toolchain_sha256"] = digest
        self.plan = self.case.sign(self.case.plan)
        self.control("RUN")
        stage = json.loads(self.stage[0])
        stage["plan_sha256"] = s.p.digest(self.plan[0])
        self.stage = self.case.sign(stage, "production-stage-approval", s.verifier.STAGE_DOMAIN,
                                    expires=self.case.now + 15)
        self.gate.backend = None
        self.gate.driver_directory = self.case.root
        driver = s.ProductionDriver.from_config(self.case.root)
        driver.check_runner()
        runner.chmod(0o700)
        before = runner.read_bytes()
        runner.write_bytes(before + b"\n")
        with self.assertRaisesRegex(s.p.ProtocolError, "production_runner_digest_mismatch"):
            driver.check_runner()
        runner.write_bytes(before)
        self.assertTrue(s.p._hex(self.call()))
