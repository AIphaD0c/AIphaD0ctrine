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
            stage = json.loads(self.stage[0])
            approval = json.loads(self.stage[1])
            value.update(plan_sha256=s.p.digest(self.plan[0]), stage="E4", job_id=stage["job_id"],
                         stage_sha256=s.p.digest(self.stage[0]), stage_approval_sha256=s.p.digest(self.stage[1]),
                         expires_at=approval["expires_at"])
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
        stage = json.loads(self.stage[0])
        stage.update(cycle_id="9" * 32, job_id="8" * 32, plan_sha256=s.p.digest(self.plan[0]))
        self.stage = self.case.sign(stage, "production-stage-approval", s.verifier.STAGE_DOMAIN,
                                    expires=self.case.now + 15)
        self.control("RUN")
        with mock.patch.object(self.gate.backend, "launch") as launch:
            with self.assertRaisesRegex(s.SupervisorError, "production_stage_already_claimed"):
                self.call()
            launch.assert_not_called()

    def test_e4_lease_blocks_e5_and_e6_after_e4_even_after_restart(self):
        self.enable_only_in_test()
        prior = self.call()
        journal = self.case.root / "cycle.json"
        saved = journal.read_bytes()
        self.assertEqual(json.loads(saved)["receipts"], [prior])
        new_gate = s.ProductionSupervisor(stop_directory=self.case.root, state_path=self.case.root,
                                         policy=self.gate.policy, context=self.gate.context, backend=Backend())
        with mock.patch.object(new_gate.backend, "launch") as launch:
            for index in (1, 2):
                stage = {"schema_version": 1, "stage": s.verifier.STAGES[index],
                         "cycle_id": self.case.plan["cycle_id"],
                         "job_id": self.case.plan["stages"][index]["job_id"],
                         "plan_sha256": s.p.digest(self.plan[0]),
                         "predecessor_receipt_sha256": prior}
                later = self.case.sign(stage, "production-stage-approval", s.verifier.STAGE_DOMAIN,
                                       expires=self.case.now + 15)
                with self.subTest(stage=stage["stage"]):
                    self.control("RUN")
                    with self.assertRaisesRegex(s.SupervisorError, "production_lease_stage_mismatch"):
                        new_gate.run_stage(self.plan, later)
                    lease = json.loads((self.case.root / "control.json").read_bytes())
                    lease.update(stage=stage["stage"], job_id=stage["job_id"],
                                 stage_sha256=s.p.digest(later[0]), stage_approval_sha256=s.p.digest(later[1]))
                    self.case.write("control.json", lease)
                    with self.assertRaisesRegex(s.SupervisorError, "production_continuation_not_ready"):
                        new_gate.run_stage(self.plan, later)
            launch.assert_not_called()
        self.assertEqual(journal.read_bytes(), saved)

    def test_legacy_and_changed_approval_leases_fail_before_launch(self):
        self.enable_only_in_test()
        with mock.patch.object(self.gate.backend, "launch") as launch:
            legacy = {"mode": "RUN", "plan_sha256": s.p.digest(self.plan[0]),
                      "expires_at": self.case.now + 15}
            self.case.write("control.json", legacy)
            with self.assertRaisesRegex(s.SupervisorError, "local_stop"):
                self.call()
            self.control("RUN")
            newer = self.case.sign(json.loads(self.stage[0]), "production-stage-approval",
                                   s.verifier.STAGE_DOMAIN, expires=self.case.now + 14)
            with self.assertRaisesRegex(s.SupervisorError, "production_lease_stage_mismatch"):
                self.call(newer)
            lease = json.loads((self.case.root / "control.json").read_bytes())
            lease["expires_at"] += 1
            self.case.write("control.json", lease)
            with self.assertRaisesRegex(s.SupervisorError, "production_lease_window_mismatch"):
                self.call()
            launch.assert_not_called()
            self.assertEqual(list(self.case.root.glob("claimed-*")), [])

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
        stage = json.loads(self.stage[0])
        stage["plan_sha256"] = s.p.digest(self.plan[0])
        self.stage = self.case.sign(stage, "production-stage-approval", s.verifier.STAGE_DOMAIN,
                                    expires=self.case.now + 15)
        self.control("RUN")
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

    def test_one_day_grant_can_verify_e4_inside_a_narrow_run_lease(self):
        self.enable_only_in_test()
        now = self.case.now
        day = {"mode": "signed_plan_manifest", "not_before": now - 60,
               "expires_at": now + 600, "max_plans": 32}
        envelope = {**self.gate.context.envelope, "f_phase_day_grant": day}
        context = dataclasses.replace(self.gate.context, envelope=envelope)
        self.gate.context = self.case.context = context
        self.gate.policy["local_production"] = envelope
        plan_bytes = self.plan[0]
        document, signature = self.case.day_grant((plan_bytes,))
        self.plan = (plan_bytes, document, signature)
        self.stage = (self.stage[0], document, signature)
        self.control("RUN")
        lease = json.loads((self.case.root/"control.json").read_bytes())
        self.case.write("control.json",dict(lease,expires_at=now+15))
        self.assertTrue(s.p._hex(self.call()))

    def test_completed_e4_continues_e5_and_e6_with_one_signed_grant(self):
        self.enable_only_in_test()
        prior_plan = self.plan[0]
        e4_receipt = self.call()
        journal = self.case.root / "cycle.json"
        saved = journal.read_bytes()
        first_claim = self.case.root / "claimed-first-f7-production"
        original_claim = first_claim.read_bytes()
        now = self.case.now
        day = {"mode": "signed_plan_manifest", "not_before": now - 60,
               "expires_at": now + 600, "max_plans": 32}
        envelope = {**self.gate.context.envelope, "f_phase_day_grant": day}
        ctx = dataclasses.replace(self.gate.context, envelope=envelope,
                                  build_sha256="7" * 64, policy_sha256="8" * 64)
        self.case.context = self.gate.context = ctx
        self.gate.policy["local_production"] = envelope
        new_plan = samples.raw(dict(self.case.plan, build_sha256=ctx.build_sha256,
                                     policy_sha256=ctx.policy_sha256))
        continuation = {"prior_plan_sha256": s.p.digest(prior_plan), "e4_receipt_sha256": e4_receipt}
        grant, signature = self.case.day_grant((new_plan,), continuation=continuation)
        self.plan = (new_plan, grant, signature)

        def prepare(stage_index, receipt, document=grant, sig=signature, selected_plan=new_plan):
            job = self.case.plan["stages"][stage_index]
            stage = samples.raw({"schema_version": 1, "stage": job["stage"],
                "cycle_id": self.case.plan["cycle_id"], "job_id": job["job_id"],
                "plan_sha256": s.p.digest(selected_plan), "predecessor_receipt_sha256": receipt})
            self.case.write("control.json", {"mode": "RUN", "stage":job["stage"],
                "job_id":job["job_id"], "plan_sha256":s.p.digest(selected_plan),
                "stage_sha256":s.p.digest(stage), "stage_approval_sha256":s.p.digest(document),
                "expires_at":now+15})
            return stage, document, sig

        incorrect = prepare(1, "0" * 64)
        with self.assertRaisesRegex(s.p.ProtocolError, "production_stage_binding_mismatch"):
            self.gate.run_stage(self.plan, incorrect, prior_plan=prior_plan)
        self.assertEqual(journal.read_bytes(), saved)
        stage = prepare(1, e4_receipt)
        with self.assertRaisesRegex(s.SupervisorError, "production_continuation_not_ready"):
            self.gate.run_stage(self.plan, stage, prior_plan=prior_plan+b" ")
        changed = samples.raw(dict(json.loads(new_plan), output_id="different"))
        changed_grant, changed_sig = self.case.day_grant((changed,), continuation=continuation)
        wrong = prepare(1, e4_receipt, changed_grant, changed_sig, changed)
        with self.assertRaisesRegex(s.SupervisorError, "production_continuation_plan_changed"):
            self.gate.run_stage((changed, changed_grant, changed_sig), wrong, prior_plan=prior_plan)
        self.assertEqual(journal.read_bytes(), saved)

        e5 = self.gate.run_stage(self.plan, prepare(1, e4_receipt), prior_plan=prior_plan)
        updated = json.loads(journal.read_bytes())
        self.assertEqual(updated["receipts"], [e4_receipt,e5])
        self.assertEqual(updated["continuation"], {**continuation,"grant_sha256":s.p.digest(grant)})
        other_grant, other_sig = self.case.day_grant((new_plan,), continuation=continuation,
                                                   expires_at=now+590)
        with self.assertRaisesRegex(s.SupervisorError, "production_continuation_not_ready"):
            self.gate.run_stage((new_plan,other_grant,other_sig),prepare(2,e5,other_grant,other_sig))

        restarted = s.ProductionSupervisor(stop_directory=self.case.root,state_path=self.case.root,
                                            policy=self.gate.policy,context=ctx,backend=Backend())
        self.control("STOP")
        with self.assertRaisesRegex(s.SupervisorError, "local_stop"):
            restarted.run_stage(self.plan,(b"",grant,signature))
        e6 = restarted.run_stage(self.plan,prepare(2,e5))
        final = json.loads(journal.read_bytes())
        self.assertEqual(final["state"],"complete")
        self.assertEqual(final["receipts"],[e4_receipt,e5,e6])
        self.assertEqual(final["deadline"],updated["deadline"])
        self.assertEqual(first_claim.read_bytes(),original_claim)
