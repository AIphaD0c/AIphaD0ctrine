import hashlib
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import maintenance_loop as loop

NOW = datetime(2026, 12, 3, 19, tzinfo=timezone.utc)
BASE = "a"*40
URL = "https://music.apple.com/fi/album/heat/123?i=456"
HEADER = b'---\ntitle: "HE@T"\nvial: 6\norder: 6\nlayout: signal\nlyrics_status: archived\n---\n'
BODY = "\nLyrics remain exactly as written.  \nÅ ä @\n".encode()
DECISION = {"decision": "metadata_review", "action": "review_metadata",
            "finding_id": "c1.unregistered", "finding_ref": "F1",
            "execution_authorized": False, "priority": "INFO"}


def evidence(url=URL, provider="apple-fi", slug="heat"):
    return {"url": url, "evidence": [{"url": url, "provider": provider,
             "kind": "catalog_discovery", "signals": [slug]}]}


def report(rows=None):
    return {"schema_version": 2, "brave_summary": {"individual_results_retained": False},
            "observations": rows if rows is not None else [evidence(URL+"&uo=4")]}


class CandidateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/"_signals").mkdir()
        self.file = self.root/"_signals/heat.md"
        self.file.write_bytes(HEADER+BODY)

    def plan(self, rows=None, decisions=None, c1=None, titles=None):
        return loop.candidates(self.root, BASE, 123, decisions if decisions is not None else [DECISION],
                               report(rows), c1 or {}, titles or {"heat": "HE@T"})

    def test_candidate_strips_tracking_and_preserves_original(self):
        candidate = self.plan()[0]
        self.assertEqual(candidate["operation"]["new_url"], URL)
        self.assertEqual(candidate["track_id"], "456")
        self.assertEqual(candidate["operation"]["base_sha256"], hashlib.sha256(HEADER+BODY).hexdigest())
        self.assertEqual(len(candidate["candidate_id"]), 64)
        self.assertEqual(self.plan(), [candidate])
        self.assertEqual(self.file.read_bytes(), HEADER+BODY)

    def test_no_change_does_not_generate_candidate(self):
        self.assertEqual(self.plan(decisions=[{**DECISION, "decision": "no_change"}]), [])

    def test_only_apple_evidence_and_unambiguous_identity(self):
        self.assertEqual(self.plan(rows=[evidence(URL, "brave")]), [])
        self.assertEqual(self.plan(rows=[evidence(URL), evidence(URL.replace("456", "457"))]), [])
        self.assertEqual(self.plan(titles={"heat": "HE@T", "other": "Heat"}), [])
        self.assertEqual(self.plan(rows=[evidence(URL, "apple-us")]), [])

    def test_country_preference(self):
        rows = [evidence(URL.replace("/fi/", "/us/"), "apple-us"), evidence(URL)]
        self.assertEqual(self.plan(rows=rows)[0]["operation"]["new_url"], URL)

    def test_destination_restrictions(self):
        for url in [URL+"&token=abc", URL+"&i=457", URL+"#fragment",
                    URL.replace("music.apple.com", "music.apple.com.evil.invalid"),
                    URL.replace("/heat/", "/%2e%2e/"), URL.replace("https:", "http:")]:
            with self.subTest(url=url):
                self.assertIsNone(loop.apple_url(url))

    def test_existing_link_only_exact_confirmed_replacement(self):
        old = URL.replace("456", "999")
        self.file.write_bytes(HEADER.replace(b"\n---\n", ('\napple_music_url: "'+old+'"\n---\n').encode())+BODY)
        self.assertEqual(self.plan(), [])
        decision = {**DECISION, "action": "verify_replacement",
                    "finding_id": "c1.missing.signal:heat:apple_music", "priority": "P2"}
        c1 = {"results": [{"id": "signal:heat:apple_music", "url": old,
                           "status": "not_found", "http_status": 404, "confirmed_missing": True}]}
        self.assertEqual(self.plan(decisions=[decision]), [])
        self.assertEqual(len(self.plan(decisions=[decision], c1=c1)), 1)
        c1["results"][0]["url"] = URL
        self.assertEqual(self.plan(decisions=[decision], c1=c1), [])

    def test_lookup_matches_track_title_artist_and_storefront(self):
        candidate = self.plan()[0]
        row = {"trackId": 456, "wrapperType": "track", "kind": "song",
               "artistName": "AIphaD0c", "trackName": "Heat", "trackViewUrl": URL+"&uo=4"}
        requester = Mock(return_value={"results": [row]})
        self.assertTrue(loop.verify_identity(candidate, {"heat": "HE@T"}, requester))
        requester.assert_called_once_with("fi", "456")
        for field, value in [("artistName", "Other"), ("trackName", "Watch"),
                             ("trackViewUrl", URL.replace("/fi/", "/us/")), ("kind", "album")]:
            with self.subTest(field=field), self.assertRaises(loop.LoopError):
                loop.verify_identity(candidate, {"heat": "HE@T"}, Mock(return_value={"results": [{**row, field: value}]}))
        with self.assertRaises(loop.LoopError):
            loop.verify_identity(candidate, {"heat": "HE@T"}, Mock(return_value={"results": [row, row]}))

    @patch.object(loop, "git", return_value=BASE)
    def test_approval_pins_gate_base_and_candidate(self, git):
        c = self.plan()[0]
        p = {"base_commit": BASE, "gate_run_id": 123, "candidates": [c], "decisions": [DECISION]}
        self.assertEqual(loop.selected(self.root, p, 123, BASE, c["candidate_id"])[0], c)
        for rid, base, cid in [(124, BASE, c["candidate_id"]), (123, "b"*40, c["candidate_id"]),
                               (123, BASE, "c"*64)]:
            with self.assertRaises(loop.LoopError):
                loop.selected(self.root, p, rid, base, cid)
        self.file.write_bytes(HEADER+BODY+b"changed")
        with self.assertRaises(ValueError):
            loop.selected(self.root, p, 123, BASE, c["candidate_id"])

    @patch.object(loop, "current_main")
    @patch.object(loop, "plan")
    def test_owner_dispatch_only(self, plan, current_main):
        for actor, event, attempt in [("other", "workflow_dispatch", "1"),
                                      ("AIphaD0c", "push", "1"),
                                      ("AIphaD0c", "workflow_dispatch", "2")]:
            with patch.dict(os.environ, {"GITHUB_ACTOR": actor, "GITHUB_EVENT_NAME": event,
                            "GITHUB_RUN_ATTEMPT": attempt, "GITHUB_REF": "refs/heads/main",
                            "C44_APPROVE": "true"}, clear=True):
                with self.assertRaises(loop.LoopError):
                    loop.approval(self.root, NOW)
        current_main.assert_not_called()
        plan.assert_not_called()

    @patch.object(loop, "approval")
    @patch.object(loop, "gh")
    def test_publish_requires_preflight_digest(self, gh, approval):
        approval.return_value = (self.plan()[0], {"candidate_sha256": "a"*64})
        with patch.dict(os.environ, {"C44_PREFLIGHT_SHA": "b"*64}):
            with self.assertRaises(loop.LoopError):
                loop.publish(self.root, NOW)
        gh.assert_not_called()


class LoopTests(unittest.TestCase):
    def test_issue_policy(self):
        rows = [{"priority": "P2", "decision": "manual_review", "finding_id": "c3.brave.coverage",
                 "action": "inspect_provider"},
                {"priority": "P2", "decision": "metadata_review", "finding_id": "c1.missing.signal:heat:apple_music",
                 "action": "verify_replacement"},
                {"priority": "P3", "decision": "observe", "finding_id": "c3.musicbrainz.coverage",
                 "action": "await_confirmation"}]
        self.assertEqual([x["finding_id"] for x in loop.issue_plan(rows)], ["c3.brave.coverage"])

    @patch.object(loop, "gh")
    def test_issue_dedup_open_and_same_gate_closed(self, gh):
        data = {"gate_run_id": 123, "issues": [{"finding_id": "c3.brave.coverage",
                "priority": "P2", "action": "inspect_provider"}]}
        for state, body in [("open", "<!-- C44-ISSUE:c3.brave.coverage -->"),
                            ("closed", "<!-- C44-ISSUE:c3.brave.coverage -->\n<!-- C44-GATE:123 -->")]:
            gh.reset_mock()
            gh.return_value = [{"state": state, "body": body}]
            self.assertEqual(loop.sync_issues(data), [])
            gh.assert_called_once()
        gh.reset_mock()
        gh.side_effect = [[], {"number": 99}]
        self.assertEqual(loop.sync_issues(data), [99])
        self.assertEqual(gh.call_args.args[0], "/issues")

    @patch.object(loop, "json_api")
    def test_latest_gate_does_not_skip_failed_run(self, api):
        def row(rid, status, event):
            return {"id": rid, "head_branch": "main", "status": "completed", "conclusion": status,
                    "event": event, "path": ".github/workflows/c4-security.yml",
                    "created_at": f"2026-12-03T1{rid}:00:00Z"}
        api.return_value = {"workflow_runs": [row(1, "success", "push"), row(2, "failure", "workflow_run")]}
        self.assertEqual(loop.latest_run(loop.GATE_WORKFLOW, {"push", "workflow_run"})["id"], 2)

    @patch.object(loop, "gh")
    def test_no_issue_requests_when_nothing_to_do(self, gh):
        self.assertEqual(loop.sync_issues({"issues": []}), [])
        gh.assert_not_called()


class MainRulesTests(unittest.TestCase):
    def rules(self):
        return [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {"type": "pull_request", "parameters": {
                "required_approving_review_count": 1, "dismiss_stale_reviews_on_push": True}},
            {"type": "required_status_checks", "parameters": {
                "strict_required_status_checks_policy": True,
                "required_status_checks": [{"context": name} for name in sorted(loop.REQUIRED_MAIN_CHECKS)]}},
        ]

    def test_active_rules_required(self):
        loop.enforce_main_rules(self.rules())
        for i in range(4):
            with self.assertRaises(loop.LoopError):
                loop.enforce_main_rules([r for j, r in enumerate(self.rules()) if j != i])

    def test_review_and_checks_cannot_be_weakened(self):
        for key, value in (("required_approving_review_count", 0), ("dismiss_stale_reviews_on_push", False)):
            rules = self.rules()
            rules[2]["parameters"][key] = value
            with self.assertRaises(loop.LoopError):
                loop.enforce_main_rules(rules)
        rules = self.rules()
        rules[3]["parameters"]["required_status_checks"].pop()
        with self.assertRaises(loop.LoopError):
            loop.enforce_main_rules(rules)

    @patch.object(loop, "gh")
    def test_unprotected_main_refuses_writer(self, gh):
        gh.side_effect = [{"object": {"sha": BASE}}, {"protected": False}]
        with self.assertRaisesRegex(loop.LoopError, "main_not_protected"):
            loop.current_main(BASE)


if __name__ == "__main__":
    unittest.main()
