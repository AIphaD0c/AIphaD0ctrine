import hashlib
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import maintenance_reporting as report
import propose_maintenance as proposal
import validate_maintenance_proposals as gate
from test_maintenance_security import sample

NOW = datetime(2026, 12, 3, 10, tzinfo=timezone.utc)
URL = "https://music.apple.com/fi/album/heat/123?i=456"
BASE = "a"*40


class DailyPolicyTests(unittest.TestCase):
    def test_one_reserved_attempt_per_utc_day(self):
        rows = [{"id": 11, "event": "schedule", "head_branch": "main",
                 "created_at": NOW.isoformat(), "run_attempt": 1},
                {"id": 12, "event": "schedule", "head_branch": "main",
                 "created_at": (NOW+timedelta(seconds=1)).isoformat(), "run_attempt": 1}]
        d = {"updated_at": NOW.isoformat()}
        proposal.scheduled_allowed(rows, 11, d, NOW)
        for rid in (12, 13):
            with self.assertRaises(proposal.ProposalError):
                proposal.scheduled_allowed(rows, rid, d, NOW)
        with self.assertRaises(proposal.ProposalError):
            proposal.scheduled_allowed(rows, 11,
                {"updated_at": (NOW-timedelta(days=1)).isoformat()}, NOW)
        rows[0]["run_attempt"] = 2
        with self.assertRaises(proposal.ProposalError):
            proposal.scheduled_allowed(rows, 11, d, NOW)

    def test_schedule_gate_requires_same_day(self):
        p, d, provenance = sample()
        provenance["proposal"]["event"] = "schedule"
        self.assertEqual(gate.check(p, d, provenance, NOW)["status"], "review_gate_passed")
        d["checked_at_utc"] = (NOW-timedelta(days=1)).isoformat()
        self.assertEqual(gate.check(p, d, provenance, NOW)["error"], "scheduled_diagnostic_not_current")


class ReportingTests(unittest.TestCase):
    def test_expiry_warns_without_claiming_key_validity(self):
        self.assertEqual(report.expiry(NOW)["date"], "2027-01-02")
        self.assertEqual(report.expiry(NOW)["source"], "estimated_initial_key_date")
        for day, expected in [(10, "renew_soon"), (5, "renew_now"), (3, "expired_date")]:
            value = report.expiry(NOW, f"2026-12-{day:02d}")
            self.assertEqual(value["status"], expected)
            self.assertFalse(value["actual_key_validity_verified"])
        self.assertEqual(report.expiry(NOW, "bad value")["status"], "invalid_expiry_configuration")

    def test_current_queue_and_duplicate_pr(self):
        original = b'---\ntitle: "HE@T"\nvial: 6\norder: 6\nlayout: signal\nlyrics_status: archived\n---\nLyrics\n'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"_signals").mkdir()
            (root/"_signals/heat.md").write_bytes(original)
            c = {"candidate_id": "b"*64, "gate_run_id": 123, "base_commit": BASE, "finding_ref": "F1",
                 "apple_artist_id": 6777230412,
                 "operation": {"path": "_signals/heat.md", "field": "apple_music_url",
                    "new_url": URL, "base_sha256": hashlib.sha256(original).hexdigest()}}
            d = [{"finding_ref": "F1", "priority": "INFO", "finding_id": "c1.unregistered"}]
            q = report.approval_queue(root, [c], d, [])
            self.assertEqual(q[0]["apple_artist_id"], 6777230412)
            with self.assertRaises(ValueError):
                report.approval_queue(root, [dict(c, apple_artist_id=42)], d, [])
            self.assertEqual(q[0]["state"], "awaiting_owner_approval")
            self.assertFalse(q[0]["identity_verified"])
            self.assertFalse(q[0]["execution_authorized"])
            self.assertIsNone(q[0]["old_url"])
            history = [{"slug": "heat", "destination_sha256": hashlib.sha256(URL.encode()).hexdigest(),
                        "state": "draft", "pr": 42}]
            self.assertEqual(report.approval_queue(root, [c], d, history)[0]["state"], "already_in_review")
            history[0]["state"] = "closed_unmerged"
            self.assertEqual(report.approval_queue(root, [c], d, history)[0]["state"], "previously_closed_review_required")
            (root/"_signals/heat.md").write_bytes(original+b"changed")
            with self.assertRaises(ValueError):
                report.approval_queue(root, [c], d, [])

    @patch.object(report.loop, "feedback", return_value=[])
    @patch.object(report, "prs", return_value=[])
    @patch.object(report, "fetch_source", return_value=({"state": "missing"}, None))
    def test_unavailable_evidence_is_not_empty_healthy_queue(self, source, prs, feedback):
        r = report.make_report(Path("."), NOW)
        self.assertEqual(r["approval_queue_state"], "blocked_or_superseded")
        self.assertEqual(r["approval_queue"], [])
        self.assertEqual(r["writes"], 0)
        self.assertEqual(r["discoverability"]["sources"]["c2"]["state"], "missing")
        self.assertNotIn("metrics", r["discoverability"]["sources"]["c2"])
        self.assertEqual(r["priority_evidence_revision_state"], "unknown")
        self.assertIn("brave_resources", r)
        self.assertIsNone(r["brave_resources"]["provider_balance"])
        self.assertIn("resource.brave.c3_evidence_unavailable",
                      {f["id"] for f in r["priority_findings"]})
        summary = report.render(r)
        self.assertIn("I4 — Brave resource governance", summary)
        self.assertIn("API key rotation", summary)

    @patch.object(report.loop, "current_main")
    @patch.object(report.loop, "plan")
    @patch.object(report.loop, "feedback", return_value=[])
    @patch.object(report, "prs", return_value=[])
    @patch.object(report, "fetch_source")
    def test_superseded_plan_is_not_actionable(self, source, prs, feedback, plan, main):
        saved = {"status": "review_gate_passed", "base_commit": BASE,
                 "gate_run_id": 1, "decisions": [], "candidates": []}
        source.side_effect = lambda key, now: ({"state": "available"}, saved if key == "c44" else None)
        plan.return_value = {**saved, "gate_run_id": 2}
        r = report.make_report(Path("."), NOW)
        self.assertEqual(r["approval_queue_state"], "blocked_or_superseded")
        main.assert_not_called()


if __name__ == "__main__":
    unittest.main()
