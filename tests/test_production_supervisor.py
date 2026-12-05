import dataclasses
import json
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest import mock

import test_production_verifier as samples
from aiphad0m import production_supervisor as s


class Backend:
    def argv_for(self, expected_stage):
        return [sys.executable, "-I", "-S", "-c", "import time; time.sleep(20)"]


class ProductionSupervisorTests(unittest.TestCase):
    def setUp(self):
        self.case = samples.ProductionVerifierTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.now = int(time.time())
        self.case.update_revocation(checked_at=self.case.now - 1, expires_at=self.case.now + 300)
        self.plan = self.case.sign(self.case.plan)
        self.stage = self.case.sign({
            "schema_version": 1, "stage": "E4", "cycle_id": self.case.plan["cycle_id"],
            "job_id": self.case.plan["stages"][0]["job_id"],
            "plan_sha256": s.p.digest(self.plan[0]), "predecessor_receipt_sha256": None,
        }, "production-stage-approval", s.verifier.STAGE_DOMAIN)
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
        self.gate.run_stage(self.plan, bundle or self.stage, expected_stage="E4",
                            predecessor_receipt_sha256=None, cycle_deadline=self.case.now + 60)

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
            with self.assertRaisesRegex(s.SupervisorError, "production_stage_already_claimed"):
                self.call()
            launch.assert_not_called()
