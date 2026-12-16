import copy
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_repository_security as policy
import continuity_guard

PIN = "a" * 40
WORKFLOW = f"""name: Example
on:
  pull_request:
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@{PIN}
        with:
          persist-credentials: false
      - run: echo ok
"""


class PolicyTests(unittest.TestCase):
    def rules(self, raw, path=".github/workflows/test.yml"):
        return {r[0] for r in policy.inspect_workflow(path, raw)}

    def test_baseline(self):
        self.assertEqual(self.rules(WORKFLOW), set())

    def test_unpinned_action(self):
        self.assertIn("unpinned_or_unsupported_action", self.rules(WORKFLOW.replace(PIN, "v6")))

    def test_checkout_credentials(self):
        self.assertIn("unsafe_checkout", self.rules(WORKFLOW.replace("false", "true")))
        self.assertIn("unsafe_checkout", self.rules(WORKFLOW.replace("persist-credentials: false",
                      "persist-credentials: false\n          ref: attacker")))

    def test_default_and_job_permissions(self):
        self.assertIn("workflow_level_write", self.rules(WORKFLOW.replace("contents: read", "contents: write")))
        self.assertIn("unexpected_write_permissions", self.rules(WORKFLOW.replace("timeout-minutes: 5",
                      "permissions:\n      contents: write\n    timeout-minutes: 5")))
        self.assertIn("invalid_workflow_yaml_or_contract", self.rules(WORKFLOW.replace("permissions:\n  contents: read\n", "")))

    def test_untrusted_event(self):
        self.assertIn("unsupported_event", self.rules(WORKFLOW.replace("pull_request:", "pull_request_target:")))

    def test_script_interpolation(self):
        expression = "$" + "{{ github.event.pull_request.title }}"
        self.assertIn("inline_expression_in_shell", self.rules(WORKFLOW.replace("echo ok", "echo " + expression)))

    def test_secret_in_unapproved_job(self):
        expression = "$" + "{{ secrets.OPENAI_API_KEY }}"
        text = WORKFLOW.replace("      - run: echo ok", "      - run: echo ok\n        env:\n          KEY: " + expression)
        self.assertIn("unexpected_secret_scope", self.rules(text))

    def test_duplicate_keys(self):
        self.assertIn("invalid_workflow_yaml_or_contract", self.rules(WORKFLOW.replace("contents: read", "contents: read\n  contents: write")))

    def test_self_hosted_and_timeout(self):
        self.assertIn("unexpected_runner", self.rules(WORKFLOW.replace("ubuntu-latest", "self-hosted")))
        self.assertIn("missing_or_excessive_timeout", self.rules(WORKFLOW.replace("timeout-minutes: 5", "timeout-minutes: 90")))

    def test_actual_repository(self):
        root = Path(__file__).resolve().parents[1]
        self.assertTrue(policy.carbon_owns_all(root))
        for path in sorted((root / ".github/workflows").glob("*.y*ml")):
            with self.subTest(path=path.name):
                self.assertEqual(policy.inspect_workflow(path.name, path.read_text()), [])

    def test_d3_exact_stop_value(self):
        for value in (None, "", "STOP", "run", "RUN ", "true", "1", "unknown"):
            with self.subTest(value=value):
                self.assertFalse(continuity_guard.enabled(value))
        self.assertTrue(continuity_guard.enabled("RUN"))

    def test_d3_cli_blocks_without_disclosing_input(self):
        script = Path(__file__).resolve().parents[1] / "scripts/continuity_guard.py"
        for value, expected in ((None, 1), ("STOP", 1), ("not-a-control-value", 1), ("RUN", 0)):
            env = dict(os.environ)
            env.pop("D3_AUTOMATION_ENABLE", None)
            if value is not None:
                env["D3_AUTOMATION_ENABLE"] = value
            result = subprocess.run([sys.executable, str(script)], env=env,
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, expected)
            self.assertNotIn("not-a-control-value", result.stdout + result.stderr)

    def test_d3_guard_tampering_blocks(self):
        root = Path(__file__).resolve().parents[1]
        for (filename, job), target in policy.D3_TARGETS.items():
            raw = (root / ".github/workflows" / filename).read_text()
            workflow = policy.yaml.load(raw, Loader=policy.StrictLoader)
            spec = workflow["jobs"][job]
            self.assertTrue(policy.d3_guard_valid((filename, job), spec, spec["steps"]))
            for mutation in ("remove", "move", "bypass", "wrong_environment",
                             "wrong_secret", "target_always", "job_continue", "target_continue"):
                with self.subTest(filename=filename, job=job, mutation=mutation):
                    altered = copy.deepcopy(workflow)
                    changed = altered["jobs"][job]
                    steps = changed["steps"]
                    index = next(i for i, step in enumerate(steps) if step.get("run") == target)
                    gate = steps[index - 1]
                    if mutation == "remove":
                        steps.pop(index - 1)
                    elif mutation == "move":
                        steps[index - 1], steps[index] = steps[index], steps[index - 1]
                    elif mutation == "bypass":
                        gate["continue-on-error"] = "true"
                    elif mutation == "wrong_environment":
                        changed["environment"] = "uncontrolled"
                    elif mutation == "wrong_secret":
                        gate["env"]["D3_AUTOMATION_ENABLE"] = "RUN"
                    elif mutation == "target_always":
                        steps[index]["if"] = "always()"
                    elif mutation == "job_continue":
                        changed["continue-on-error"] = "true"
                    elif mutation == "target_continue":
                        steps[index]["continue-on-error"] = "true"
                    findings = policy.inspect_workflow(filename, policy.yaml.safe_dump(altered))
                    self.assertIn(("missing_or_unsafe_d3_guard", filename, job), findings)

    def test_i3_reservation_scope_tampering_blocks(self):
        path = Path(__file__).resolve().parents[1] / ".github/workflows/c3-external-signals.yml"
        workflow = policy.yaml.load(path.read_text(), Loader=policy.StrictLoader)
        spec = workflow["jobs"]["observe"]
        self.assertTrue(policy.i3_guard_valid(workflow, spec, spec["steps"]))
        for mutation in ("remove_receipt", "unconditional_secret", "wrong_path", "parallel"):
            altered = copy.deepcopy(workflow)
            changed = altered["jobs"]["observe"]
            steps = changed["steps"]
            i = next(i for i, s in enumerate(steps) if s.get("id") == "reservation")
            if mutation == "remove_receipt":
                steps.pop(i)
            elif mutation == "unconditional_secret":
                steps[i+2]["env"]["BRAVE_SEARCH_API_KEY"] = "$" + "{{ secrets.BRAVE_SEARCH_API_KEY }}"
            elif mutation == "wrong_path":
                steps[i]["with"]["path"] = "c3-report/"
            else:
                altered["concurrency"]["cancel-in-progress"] = "true"
            self.assertIn("missing_or_unsafe_i3_reservation_guard",
                          self.rules(policy.yaml.safe_dump(altered), path.name))

    def test_carbon_owns_every_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / ".github" / "CODEOWNERS"
            path.parent.mkdir()
            self.assertFalse(policy.carbon_owns_all(root))
            for content in ("", "# no owners", "* @AIphaC0d", "* @AIphaD0c @AIphaC0d",
                            "* @AIphaD0c\n/docs/ @AIphaC0d", "* @AIphaD0c\n/.github/"):
                with self.subTest(content=content):
                    path.write_text(content)
                    self.assertFalse(policy.carbon_owns_all(root))
            path.write_text("# Carbon\n\n* @AIphaD0c\n")
            self.assertTrue(policy.carbon_owns_all(root))
            file = path.rename(root / "owners")
            path.symlink_to(file)
            self.assertFalse(policy.carbon_owns_all(root))

    def test_tracked_credentials_and_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (root / ".github/workflows").mkdir(parents=True)
            (root / ".github/workflows/test.yml").write_text(WORKFLOW)
            (root / ".env").write_text("EXAMPLE=not-a-real-secret")
            (root / "c42-report").mkdir()
            (root / "c42-report/report.json").write_text("{}")
            (root / "example.txt").write_text("ghp_" + "Z" * 36)
            subprocess.run(["git", "-C", tmp, "add", "."], check=True)
            result = policy.inspect_repository(root)
            self.assertIn(("carbon_codeowners_required", ".github/CODEOWNERS", "repository"), result)
            self.assertIn(("sensitive_filename", ".env", "repository"), result)
            self.assertIn(("tracked_local_evidence", "c42-report/report.json", "repository"), result)
            self.assertIn(("possible_credential", "example.txt", "repository"), result)


if __name__ == "__main__":
    unittest.main()
