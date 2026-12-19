"""K7.4 writer contract. All GitHub requests stay in memory."""
import base64
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from test_maintenance_loop import BASE, BODY, DECISION, HEADER, NOW, loop, report


class BranchFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        for path in ("_data/artist_platforms.yml", ".github/CODEOWNERS", ".github/policy/constitution.json"):
            (root/path).parent.mkdir(parents=True, exist_ok=True)
            (root/path).write_bytes((Path(__file__).resolve().parents[1]/path).read_bytes())
        self.path = "_signals/heat.md"
        (root/"_signals").mkdir()
        (root/self.path).write_bytes(HEADER+BODY)
        self.c, = loop.candidates(root, BASE, 123, [DECISION], report(), {}, {"heat": "HE@T"})
        self.branch = loop.BRANCH_PREFIX+self.c["candidate_id"]
        self.head = "b"*40
        self.ref = "refs/heads/"+self.branch
        self.file = loop.guard.preview(root, self.c["operation"], DECISION)["candidate_bytes"]
        self.content = base64.encodebytes(self.file).decode("ascii")
        self.revision = {"sha": self.head, "parents": [{"sha": BASE}],
                         "files": [{"filename": self.path, "status": "modified", "sha": "c"*40}]}
        self.remote = {"type": "file", "path": self.path, "encoding": "base64",
                       "size": len(self.file), "sha": "c"*40, "content": self.content}
        self.tip = {"ref": self.ref, "object": {"type": "commit", "sha": self.head}}
        self.api = {"/git/refs": {"ref": self.ref, "object": {"sha": BASE}},
               "/contents/"+self.path: {"commit": {"sha": self.head}},
               "/commits/"+self.head: self.revision, "/contents/"+self.path+"?ref="+self.head: self.remote,
               "/git/ref/heads/"+self.branch: self.tip}
        self.gh = self.enterContext(patch.object(loop, "gh", side_effect=lambda route, *args: self.api[route]))
        self.enterContext(patch.object(loop, "git", return_value=BASE))
        self.main = self.enterContext(patch.object(loop, "current_main"))
        self.gate = {"id": 123, "head_sha": BASE, "run_attempt": 1, "conclusion": "success"}
        self.ready = self.enterContext(patch.object(loop.gate, "ready_run", return_value=self.gate))
        self.plan = {"base_commit": BASE, "gate_run_id": 123, "candidates": [self.c],
                     "status": "review_gate_passed", "decisions": [DECISION], "proposal_run_id": 122,
                     "diagnostic_run_id": 121, "issues": [], "additional_findings": 0, "unproposed_refs": []}
        self.enterContext(patch.object(loop, "plan", return_value=self.plan))


class BranchTests(BranchFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, {
            "GITHUB_REPOSITORY": loop.REPO, "GITHUB_REPOSITORY_ID": "1202625827",
            "GITHUB_REPOSITORY_OWNER_ID": "273951503", "GITHUB_ACTOR_ID": "273951503",
            "GITHUB_ACTOR": "AIphaD0c", "GITHUB_TRIGGERING_ACTOR": "AIphaD0c",
            "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_RUN_ID": "321", "GITHUB_REF": "refs/heads/main", "C44_APPROVE": "true",
            "C44_GATE_RUN": "123", "C44_BASE": BASE, "C44_CANDIDATE": self.c["candidate_id"],
            "C44_PREFLIGHT_SHA": self.c["candidate_sha256"], "C44_HANDOFF_DIR": str(self.root/"out")}, clear=True))
        self.enterContext(patch.object(sys, "argv", ["loop", "publish", "--root", str(self.root)]))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    def test_writer_cli_only_creates_one_branch_and_one_commit(self):
        loop.main()
        calls = self.gh.call_args_list
        self.assertEqual([c.args[0] for c in calls], [
            "/git/refs", "/contents/"+self.path, "/commits/"+self.head,
            "/contents/"+self.path+"?ref="+self.head, "/git/ref/heads/"+self.branch])
        self.assertEqual(calls[0].args[1:], ({"ref": self.ref, "sha": BASE}, "POST"))
        self.assertEqual(calls[1].args[2], "PUT")
        self.assertEqual(calls[1].args[1]["branch"], self.branch)
        self.assertEqual(base64.b64decode(calls[1].args[1]["content"]), self.file)
        self.assertTrue(all(len(c.args) == 1 and not c.kwargs for c in calls[2:]))
        self.main.assert_called_with(BASE)
        receipt = json.loads((self.root/"out/handoff.json").read_bytes())
        self.assertEqual(receipt, {"schema_version": 1, "status": "branch_prepared", "run_id": 321,
                                    "repository": loop.REPO, "branch": self.branch, "head_sha": self.head,
                                    "candidate": self.c, "execution_authorized": False})
        self.assertIn("K7.4 321", self.output.getvalue())

    def test_wrong_dispatch_or_approval_never_reaches_writer(self):
        for key, value in (("GITHUB_RUN_ID", "0"), ("GITHUB_RUN_ATTEMPT", "2"),
                           ("C44_GATE_RUN", "124"), ("C44_BASE", "d"*40),
                           ("C44_CANDIDATE", "d"*64), ("C44_PREFLIGHT_SHA", "e"*64)):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}), self.assertRaises(loop.LoopError):
                loop.publish(self.root, NOW)
            self.gh.assert_not_called()

    def test_existing_branch_stops_without_retry_or_receipt(self):
        self.gh.side_effect = loop.LoopError("github_request_failed")
        with self.assertRaises(SystemExit):
            loop.main()
        self.gh.assert_called_once_with("/git/refs", {"ref": self.ref, "sha": BASE}, "POST")
        self.assertFalse((self.root/"out/handoff.json").exists())

    def test_gate_must_still_cover_the_approved_base_before_writing(self):
        for change in ({"head_sha": "d"*40}, {"id": 124}, {"run_attempt": 2}, {"conclusion": "failure"}):
            with self.subTest(change=change), patch.dict(self.gate, change), self.assertRaises(loop.LoopError):
                loop.publish(self.root, NOW)
            self.gh.assert_not_called()

    def test_wrong_parent_diff_bytes_or_ref_rejects_branch(self):
        for obj, change in (
                (self.revision, {"parents": [{"sha": "d"*40}]}),
                (self.revision, {"parents": [{"sha": BASE}]*2}),
                (self.revision, {"files": self.revision["files"]*2}),
                (self.remote, {"content": base64.b64encode(b"X"+self.file[1:]).decode()}),
                (self.tip, {"object": {"type": "commit", "sha": "d"*40}})):
            with self.subTest(key=list(change)), patch.dict(obj, change), self.assertRaises(loop.LoopError):
                loop.verify_branch(self.c, self.head)

    def test_main_advancing_after_write_suppresses_receipt(self):
        self.main.side_effect = [None, None, loop.LoopError("main_advanced")]
        with self.assertRaises(SystemExit):
            loop.main()
        self.assertIn("main_advanced", self.output.getvalue())
        self.assertFalse((self.root/"out/handoff.json").exists())
