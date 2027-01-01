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

    def test_job_permission_ceilings(self):
        extra = WORKFLOW.replace("contents: read", "contents: read\n  packages: read")
        self.assertIn("unexpected_workflow_read_permissions", self.rules(extra))
        root = Path(__file__).resolve().parents[1]
        for path in sorted((root / ".github/workflows").glob("*.y*ml")):
            workflow = policy.yaml.load(path.read_text(), Loader=policy.StrictLoader)
            for job in workflow["jobs"]:
                for level in ("read", "write"):
                    with self.subTest(path=path.name, job=job, level=level):
                        altered = copy.deepcopy(workflow)
                        spec = altered["jobs"][job]
                        spec["permissions"] = dict(spec.get("permissions", altered["permissions"]), packages=level)
                        findings = policy.inspect_workflow(path.name, policy.yaml.safe_dump(altered))
                        self.assertIn((f"unexpected_{level}_permissions", path.name, job), findings)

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

    def test_codeql_comparison(self):
        path = Path(__file__).resolve().parents[1] / ".github/workflows/codeql.yml"
        workflow = policy.yaml.load(path.read_text(), Loader=policy.StrictLoader)
        job = workflow["jobs"]["codeql"]
        matrix = job["strategy"]["matrix"]
        init, analyze = [step for step in job["steps"]
                         if step.get("uses", "").startswith("github/codeql-action/")]
        # Matrix ordering and immutable action updates preserve the categories.
        matrix["language"].reverse()
        analyze["uses"] = "github/codeql-action/analyze@" + PIN
        self.assertEqual(self.rules(policy.yaml.safe_dump(workflow), path.name), set())
        for target, key, value in (
            (workflow["on"], "pull_request", None),
            (workflow["on"], "push", {"branches": ["dev"]}),
            (job, "name", "CodeQL"),
            (job, "if", "github.event_name == 'push'"),
            (matrix, "language", ["python", "actions"]),
            (matrix, "language", dict.fromkeys(matrix["language"], "invalid")),
            (matrix, "exclude", [{"language": "python"}]),
            (init["with"], "languages", "python"),
            (init["with"], "queries", None),
            (analyze, "if", "false"),
            (analyze["with"], "upload", "never"),
            (analyze["with"], "ref", "refs/heads/main"),
            (analyze["with"], "skip-queries", "true"),
            (analyze["with"], "category", None),
            (analyze["with"], "category", ".github/workflows/codeql.yml:codeql"),
            (analyze["with"], "category", "/language:${{ matrix.language }}/${{ github.ref }}"),
            (workflow["jobs"], "codeql", None),
        ):
            with self.subTest(key=key, value=value):
                original = target.copy()
                if value is None:
                    del target[key]
                else:
                    target[key] = value
                raw = policy.yaml.safe_dump(workflow)
                target.clear()
                target.update(original)
                self.assertIn("codeql_comparison_contract", self.rules(raw, path.name))

    def test_verified_history_step_required_for_both_baselines(self):
        for workflow in ("c1-link-monitor.yml", "c3-external-signals.yml"):
            raw = (Path(__file__).resolve().parents[1] / ".github/workflows" / workflow).read_text()
            command = "python scripts/collect_maintenance_evidence.py --previous " + workflow[:2]
            for replacement in ("echo ignored", command + "\n        continue-on-error: true"):
                with self.subTest(workflow=workflow, replacement=replacement):
                    self.assertIn("missing_verified_history", self.rules(raw.replace(command, replacement), workflow))

    def test_d3_exact_stop_value(self):
        for value in (None, "", "STOP", "run", "RUN ", "true", "1", "unknown"):
            with self.subTest(value=value):
                self.assertFalse(continuity_guard.enabled(value))
        self.assertTrue(continuity_guard.enabled("RUN"))

    def test_d3_cli_blocks_without_disclosing_input(self):
        script = Path(__file__).resolve().parents[1] / "scripts/continuity_guard.py"
        for value, expected in ((None, 1), ("", 1), ("STOP", 1), ("RUN\n", 1), ("not-a-control-value", 1), ("RUN", 0)):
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
        self.assertEqual(set(policy.D3_TARGETS), {
            ("c1-link-monitor.yml", "monitor"), ("c3-external-signals.yml", "observe"),
            ("c4-proposals.yml", "propose"), ("c4-loop.yml", "issues"),
            ("c4-loop.yml", "preflight"), ("c4-loop.yml", "prepare-branch"),
        })
        for (filename, job), target in policy.D3_TARGETS.items():
            raw = (root / ".github/workflows" / filename).read_text()
            workflow = policy.yaml.load(raw, Loader=policy.StrictLoader)
            spec = workflow["jobs"][job]
            self.assertTrue(policy.d3_guard_valid((filename, job), spec, spec["steps"]))
            for mutation in ("remove", "move", "bypass", "wrong_environment",
                             "wrong_secret", "target_always", "job_continue", "target_continue",
                             "job_condition", "missing_dependency", "parallel", "shell_override"):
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
                    elif mutation == "job_condition":
                        changed["if"] = "always()"
                    elif mutation == "missing_dependency":
                        del changed["needs"]
                    elif mutation == "parallel":
                        changed["strategy"] = {"matrix": {"replica": ["1", "2"]}}
                    elif mutation == "shell_override":
                        changed["defaults"] = {"run": {"shell": "custom"}}
                    findings = policy.inspect_workflow(filename, policy.yaml.safe_dump(altered))
                    self.assertIn(("missing_or_unsafe_d3_guard", filename, job), findings)

    def test_c44_writer_cannot_obtain_pr_permissions(self):
        path = Path(__file__).resolve().parents[1] / ".github/workflows/c4-loop.yml"
        workflow = policy.yaml.load(path.read_text(), Loader=policy.StrictLoader)
        perms = workflow["jobs"]["prepare-branch"]["permissions"]
        self.assertEqual(perms, {"contents": "write", "actions": "read"})
        for level in ("write", "read"):
            perms["pull-requests"] = level
            self.assertIn(f"unexpected_{level}_permissions", self.rules(policy.yaml.safe_dump(workflow), path.name))

    def test_c44_requires_owner_bound_handoff_on_success_only(self):
        path = Path(__file__).resolve().parents[1] / ".github/workflows/c4-loop.yml"
        raw = path.read_text()
        for mutation in ("remove", "always", "ignore", "overbroad", "changed_gate", "missing_digest",
                         "implicit_authority", "untrusted_directory", "replacement", "duplicate"):
            with self.subTest(mutation=mutation):
                workflow = policy.yaml.load(raw, Loader=policy.StrictLoader)
                steps = workflow["jobs"]["prepare-branch"]["steps"]
                writer, upload = steps[-2:]
                if mutation == "remove":
                    steps.pop()
                elif mutation == "always":
                    upload["if"] = "always()"
                elif mutation == "ignore":
                    upload["with"]["if-no-files-found"] = "ignore"
                elif mutation == "overbroad":
                    upload["with"]["path"] = policy.HANDOFF_DIR + "/*"
                elif mutation == "changed_gate":
                    writer["env"]["C44_GATE_RUN"] = "123"
                elif mutation == "missing_digest":
                    del writer["env"]["C44_PREFLIGHT_SHA"]
                elif mutation == "implicit_authority":
                    workflow["on"]["workflow_dispatch"]["inputs"]["approve_pr"]["default"] = "true"
                elif mutation == "untrusted_directory":
                    writer["env"]["C44_HANDOFF_DIR"] = "."
                elif mutation == "replacement":
                    upload["with"]["overwrite"] = "true"
                elif mutation == "duplicate":
                    workflow["jobs"]["plan"]["steps"].append(copy.deepcopy(upload))
                rule = "misplaced_c44_handoff" if mutation == "duplicate" else "missing_or_unsafe_c44_handoff"
                self.assertIn(rule, self.rules(policy.yaml.safe_dump(workflow), path.name))

    def test_d3_cannot_move_privileged_commands_into_other_jobs(self):
        for target in policy.D3_TARGETS.values():
            with self.subTest(target=target):
                self.assertIn("misplaced_d3_operation", self.rules(WORKFLOW.replace("echo ok", target)))

    def test_d3_cannot_detach_plan_from_upstream_validation(self):
        path = Path(__file__).resolve().parents[1] / ".github/workflows/c4-loop.yml"
        workflow = policy.yaml.load(path.read_text(), Loader=policy.StrictLoader)
        del workflow["jobs"]["plan"]["needs"]
        self.assertIn("missing_d3_plan_dependency", self.rules(policy.yaml.safe_dump(workflow), path.name))

    def test_d3_live_secret_must_stay_on_guarded_step(self):
        path = Path(__file__).resolve().parents[1] / ".github/workflows/c4-proposals.yml"
        workflow = policy.yaml.load(path.read_text(), Loader=policy.StrictLoader)
        steps = workflow["jobs"]["propose"]["steps"]
        target = policy.D3_TARGETS[(path.name, "propose")]
        live = next(s for s in steps if s.get("run") == target)
        self.assertEqual(live["if"], policy.D3_LIVE_IF)
        dry = next(s for s in steps if s.get("run") == "python scripts/propose_maintenance.py")
        self.assertFalse(policy.contains_secret(dry))
        steps.insert(0, {"run": target + " --other", "env": dict(live["env"])})
        self.assertIn("unexpected_secret_scope", self.rules(policy.yaml.safe_dump(workflow), path.name))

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
            self.assertIn(("missing_codeql_workflow", ".github/workflows/codeql.yml", "repository"), result)
            self.assertEqual({name for rule, name, _ in result if rule == "missing_d3_workflow"},
                             {".github/workflows/" + filename for filename, _ in policy.D3_TARGETS})
            self.assertIn(("carbon_codeowners_required", ".github/CODEOWNERS", "repository"), result)
            self.assertIn(("sensitive_filename", ".env", "repository"), result)
            self.assertIn(("tracked_local_evidence", "c42-report/report.json", "repository"), result)
            self.assertIn(("possible_credential", "example.txt", "repository"), result)


if __name__ == "__main__":
    unittest.main()
