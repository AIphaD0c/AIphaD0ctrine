import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_repository_security as policy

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
        for path in sorted((root / ".github/workflows").glob("*.y*ml")):
            with self.subTest(path=path.name):
                self.assertEqual(policy.inspect_workflow(path.name, path.read_text()), [])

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
            self.assertIn(("sensitive_filename", ".env", "repository"), result)
            self.assertIn(("tracked_local_evidence", "c42-report/report.json", "repository"), result)
            self.assertIn(("possible_credential", "example.txt", "repository"), result)


if __name__ == "__main__":
    unittest.main()
