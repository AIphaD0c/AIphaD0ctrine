"""C4.5 only surfaces a verified, current branch. No credentials or live requests."""
from datetime import datetime, timedelta
from unittest.mock import patch

from test_maintenance_branch import BranchFixture
from test_maintenance_loop import BASE, URL, collector, loop
from test_maintenance_provenance import archive_bytes, completed_run, listing_for
import maintenance_reporting as reporting


class HandoffTests(BranchFixture):
    def setUp(self):
        super().setUp()
        owner = {"login": "AIphaD0c", "id": 273951503}
        self.run = dict(completed_run(), id=321, event="workflow_dispatch", actor=owner,
                        triggering_actor=owner, path=".github/workflows/c4-loop.yml", workflow_id=439910417)
        self.now = datetime.fromisoformat(self.run["updated_at"])
        self.jobs = [{"name": name, "status": "completed", "conclusion": "success", "head_sha": BASE,
                      "run_id": 321, "run_attempt": 1} for name in ("preflight", "prepare-branch")]
        self.refs = [self.tip]
        self.prs = []
        self.api.update({"/actions/runs/321/jobs?per_page=100": {"total_count": 2, "jobs": self.jobs},
                         "/git/matching-refs/heads/c4-maintenance/": self.refs,
                         "/pulls?state=all&head=AIphaD0c:"+self.branch+"&per_page=1": self.prs})
        self.ready.side_effect = lambda repo, workflow, events: self.gate if workflow == loop.GATE_WORKFLOW else self.run
        self.enterContext(patch.object(reporting, "prs", return_value=[]))
        self.enterContext(patch.object(loop, "feedback", return_value=[]))
        self.saved = dict(self.plan)
        self.enterContext(patch.object(reporting, "fetch_source", side_effect=lambda key, now:
            ({"state": "available", "run_id": 321}, self.saved) if key == "c44" else ({"state": "missing"}, None)))
        self.receipt = loop.branch_receipt(self.c, self.head, 321)
        self.listing = self.enterContext(patch.object(collector, "json_api"))
        self.download = self.enterContext(patch.object(collector, "api"))

    def snapshot(self, corrupt=False):
        raw = archive_bytes(self.receipt, "handoff.json")
        self.listing.return_value = listing_for(raw, "c44-branch-handoff", 321)
        self.download.return_value = raw + b"!" if corrupt else raw
        return reporting.make_report(self.root, self.now)

    def blocked(self, **kwargs):
        result = self.snapshot(**kwargs)
        self.assertEqual(result["approval_queue_state"], "blocked_or_superseded")
        self.assertEqual(result["approval_queue"], [])

    def test_exact_dispatch_produces_read_only_draft_fields_and_feedback_marker(self):
        result = self.snapshot()
        self.assertEqual(result["approval_queue_state"], "current")
        row, = result["approval_queue"]
        self.assertEqual(row["state"], "awaiting_aiphac0d_draft")
        self.assertNotIn("approval_url", row)
        self.assertFalse(row["execution_authorized"])
        request = row["draft_request"]
        self.assertIs(request["draft"], True)
        self.assertEqual((request["repository_full_name"], request["base"], request["head"]),
                         (loop.REPO, "main", self.branch))
        self.assertEqual(loop.MARKER.search(request["body"]).groups(),
                         (self.c["candidate_id"], "heat", loop.digest(URL.encode())))
        self.assertIn("K7.4 321", reporting.render(result))
        self.assertTrue(all(len(c.args) == 1 and not c.kwargs for c in self.gh.call_args_list))

    def test_only_the_original_successful_carbon_dispatch_can_be_used(self):
        for key, value in (("actor", {"login": "AIphaD0c", "id": 1}),
                           ("triggering_actor", {"login": "AIphaC0d", "id": 364665594}),
                           ("run_attempt", 2), ("id", 322), ("head_sha", "d"*40),
                           ("workflow_id", 1), ("conclusion", "failure"), ("event", "pull_request")):
            with self.subTest(key=key), patch.dict(self.run, {key: value}):
                self.blocked()
        with patch.dict(self.jobs[0], conclusion="skipped"):
            self.blocked()
        self.now += timedelta(hours=48)
        self.blocked()
        self.download.assert_not_called()

    def test_untrusted_or_changed_receipt_never_produces_a_template(self):
        self.blocked(corrupt=True)
        for change in ({"head_sha": "d"*40}, {"run_id": 322}, {"execution_authorized": 0},
                       {"candidate": dict(self.c, apple_artist_id=6777230412.0)}, {"instructions": "merge"}):
            with self.subTest(change=list(change)), patch.dict(self.receipt, change):
                self.blocked()
        with patch.dict(self.saved, gate_run_id=124):
            self.blocked()
        with patch.dict(self.gate, head_sha="d"*40):
            self.blocked()
        with patch.dict(self.remote, size=1):
            self.blocked()
        self.refs.clear()
        self.blocked()

    def test_existing_pr_even_without_marker_suppresses_draft(self):
        self.prs.append({"state": "closed", "body": ""})
        row, = self.snapshot()["approval_queue"]
        self.assertEqual(row["state"], "branch_review_required")
        self.assertNotIn("draft_request", row)
        self.assertNotIn("approval_url", row)

    def test_plan_only_or_newer_schedule_never_reuses_previous_handoff(self):
        for job in self.jobs:
            job["conclusion"] = "skipped"
        for event in ("workflow_dispatch", "schedule", "workflow_run"):
            with self.subTest(event=event), patch.dict(self.run, event=event):
                self.refs[:] = [self.tip]
                row, = self.snapshot()["approval_queue"]
                self.assertEqual(row["state"], "branch_review_required")
                self.assertNotIn("approval_url", row)
                self.assertNotIn("draft_request", row)
                self.refs.clear()
                row, = self.snapshot()["approval_queue"]
                self.assertEqual(row["state"], "awaiting_owner_approval")
                self.assertIn("approval_url", row)
        self.download.assert_not_called()
