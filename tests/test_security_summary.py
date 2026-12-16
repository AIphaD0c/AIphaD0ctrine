"""Offline checks for the D1 owner summary, including a real two-parent merge."""
from contextlib import chdir, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import summarize_security_changes as summary


class SecuritySummaryTests(unittest.TestCase):
    def test_merge_uses_base_and_head_and_only_emits_fixed_labels(self):
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            def git(*args):
                return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
                                                "-c", "commit.gpgsign=false", *args], text=True).strip()
            git("init", "-q", "-b", "base")
            workflow = Path(".github/workflows/c4-loop.yml")
            workflow.parent.mkdir(parents=True)
            workflow.write_text("permissions: {contents: read}\njobs: {private_job: {}}\n")
            git("add", ".")
            git("commit", "-qm", "base")
            base = git("rev-parse", "HEAD")
            git("checkout", "-qb", "topic")
            workflow.write_text("permissions: {contents: read}\njobs:\n  private_job:\n"
                                "    permissions: {issues: write}\n"
                                "    env: {KEY: '" + "$" + "{{ secrets.PRIVATE_KEY }}'}\n")
            Path("scripts").mkdir()
            Path("scripts/brave_budget.py").write_text("private_source")
            Path("scripts/private\n## heading").touch()
            git("add", ".")
            git("commit", "-qm", "head")
            head = git("rev-parse", "HEAD")
            git("checkout", "-q", "base")
            git("merge", "-q", "--no-ff", "-m", "test merge", "topic")
            result = summary.summarize({"base": {"sha": base}, "head": {"sha": head}})
            for expected in ("3 sensitive files", "removed contents read", "added issues write",
                             "added job referencing secrets", "Brave", "draft PRs"):
                self.assertIn(expected, result)
            self.assertNotIn("private", result.lower())
            self.assertNotIn("heading", result)

    @patch.object(summary, "git")
    def test_deletion_and_ordinary_content(self, git):
        pr = {"base": {"sha": "base"}, "head": {"sha": "head"}}
        git.side_effect = [b"base\nhead\n", b"D\0.github/workflows/site.yml\0M\0docs/D2.md\0",
                           b"permissions: {pages: write}\njobs: {deploy: {}}"]
        result = summary.summarize(pr)
        self.assertIn("2 sensitive files", result)
        self.assertIn("removed pages write", result)
        git.side_effect = [b"base\nhead\n", b"M\0_signals/heat.md\0"]
        self.assertEqual(summary.summarize(pr), "")

    @patch.object(summary, "git", return_value=b"unexpected\nhead\n")
    def test_comparison_unavailable_is_explicit(self, git):
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), redirect_stdout(io.StringIO()):
            event = {"pull_request": {"base": {"sha": "base"}, "head": {"sha": "head"}}}
            Path("event").write_text(json.dumps(event))
            with patch.dict(os.environ, GITHUB_EVENT_PATH="event", GITHUB_STEP_SUMMARY="summary"):
                summary.main()
            self.assertIn("comparison unavailable", Path("summary").read_text())
            git.assert_called_once()
