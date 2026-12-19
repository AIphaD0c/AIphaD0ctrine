import ast
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import maintenance_loop as loop
import collect_maintenance_evidence as collector
from test_maintenance_provenance import completed_run, listing_for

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
             "kind": "catalog_discovery", "signals": [slug], "apple_artist_id": 6777230412}]}


def report(rows=None):
    return {"schema_version": 2, "brave_summary": {"individual_results_retained": False},
            "observations": rows if rows is not None else [evidence(URL+"&uo=4")]}


class CandidateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        registry = Path("_data/artist_platforms.yml")
        (self.root/registry.parent).mkdir()
        (self.root/registry).write_bytes((Path(__file__).resolve().parents[1]/registry).read_bytes())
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
        self.assertEqual(candidate["apple_artist_id"], 6777230412)
        fields = dict(candidate)
        cid = fields.pop("candidate_id")
        self.assertEqual(cid, loop.digest(loop.canonical(fields)))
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

    def test_artist_id_required_on_matching_evidence_and_in_registry(self):
        wrong = evidence()
        record = wrong["evidence"][0]
        del record["apple_artist_id"]
        self.assertEqual(self.plan([wrong]), [])
        for value in (None, 42, "6777230412", 6777230412.0, True):
            with self.subTest(value=value):
                record["apple_artist_id"] = value
                self.assertEqual(self.plan([wrong]), [])
        other = evidence(URL.replace("456", "457"))
        self.assertEqual(self.plan([wrong, other]), self.plan([other]))
        registry = self.root / "_data/artist_platforms.yml"
        registry.write_text(registry.read_text().replace("6777230412", "1234567890"))
        with self.assertRaisesRegex(loop.LoopError, "apple_registry_invalid"):
            self.plan()

    def test_c3_to_c45_preserves_identity_without_authorizing_execution(self):
        import observe_external_signals as c3
        import maintenance_reporting as c45
        rows = {"heat": {"title": "HE@T", "registered_release_links": []}}
        track = {"artistId": 6777230412, "artistName": "AIphaD0c", "trackName": "Heat",
                 "trackId": 456, "trackViewUrl": URL+"&uo=4"}
        with patch.object(c3, "get_json", return_value={"results": [track]}):
            source = c3.report(rows, [], c3.apple(rows, "fi"), [], NOW)
        saved = json.loads(json.dumps(source))
        def queue():
            candidates = loop.candidates(self.root, BASE, 123, [DECISION], saved, {}, {"heat": "HE@T"})
            return c45.approval_queue(self.root, candidates, [DECISION], [])
        item, = queue()
        self.assertEqual(item["apple_artist_id"], 6777230412)
        self.assertFalse(item["identity_verified"])
        self.assertFalse(item["execution_authorized"])
        del saved["observations"][0]["evidence"][0]["apple_artist_id"]
        self.assertEqual(queue(), [])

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

    @patch.object(loop, "build_opener")
    def test_ambiguous_apple_lookup_stops_preflight(self, opener):
        body = b'{"results":[{"artistId":42,"artistId":6777230412}]}'
        opener.return_value.open.return_value = io.BytesIO(body)
        with self.assertRaisesRegex(loop.LoopError, "independent_apple_lookup_unavailable"):
            loop.lookup("fi", "456")

    def test_lookup_matches_track_title_artist_and_storefront(self):
        candidate = self.plan()[0]
        row = {"trackId": 456, "wrapperType": "track", "kind": "song", "artistId": 6777230412,
               "artistName": "AIphaD0c", "trackName": "Heat", "trackViewUrl": URL+"&uo=4"}
        requester = Mock(return_value={"results": [row]})
        self.assertTrue(loop.verify_identity(candidate, {"heat": "HE@T"}, requester))
        requester.assert_called_once_with("fi", "456")
        for value in (42, "6777230412", 6777230412.0, True, None):
            changed = dict(row, artistId=value)
            if value is None:
                del changed["artistId"]
            with self.subTest(value=value), self.assertRaisesRegex(loop.LoopError, "apple_artist_id_mismatch"):
                loop.verify_identity(candidate, {"heat": "HE@T"}, Mock(return_value={"results": [changed]}))
        with self.assertRaisesRegex(loop.LoopError, "apple_artist_id_mismatch"):
            loop.verify_identity(dict(candidate, apple_artist_id=42), {"heat": "HE@T"}, requester)
        requester.assert_called_once()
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
        with patch.dict(c, apple_artist_id=42), self.assertRaisesRegex(loop.LoopError, "apple_artist_id_mismatch"):
            loop.selected(self.root, p, 123, BASE, c["candidate_id"])
        for rid, base, cid in [(124, BASE, c["candidate_id"]), (123, "b"*40, c["candidate_id"]),
                               (123, BASE, "c"*64)]:
            with self.assertRaises(loop.LoopError):
                loop.selected(self.root, p, rid, base, cid)
        self.file.write_bytes(HEADER+BODY+b"changed")
        with self.assertRaises(ValueError):
            loop.selected(self.root, p, 123, BASE, c["candidate_id"])

    @patch.object(loop, "current_main")
    @patch.object(loop, "plan")
    def test_carbon_and_codeowners_are_required_before_staging(self, plan, current_main):
        c = self.plan()[0]
        plan.return_value = {"base_commit": BASE, "gate_run_id": 123,
                             "candidates": [c], "decisions": [DECISION]}
        env = {"GITHUB_REPOSITORY": loop.REPO, "GITHUB_REPOSITORY_ID": "1202625827",
               "GITHUB_REPOSITORY_OWNER_ID": "273951503", "GITHUB_ACTOR_ID": "273951503",
               "GITHUB_ACTOR": "AIphaD0c", "GITHUB_TRIGGERING_ACTOR": "AIphaD0c",
               "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_RUN_ATTEMPT": "1",
               "GITHUB_REF": "refs/heads/main", "C44_APPROVE": "true", "C44_GATE_RUN": "123",
               "C44_BASE": BASE, "C44_CANDIDATE": c["candidate_id"]}
        with patch.dict(os.environ, env, clear=True), patch.object(loop, "git", return_value=BASE):
            with self.assertRaisesRegex(loop.LoopError, "carbon_codeowners_required"):
                loop.approval(self.root, NOW)
            (self.root / ".github").mkdir()
            (self.root / ".github" / "CODEOWNERS").write_text("* @AIphaD0c\n")
            for change in ({"GITHUB_ACTOR_ID": "364665594"}, {"C44_APPROVE": "false"}):
                with patch.dict(os.environ, change), self.assertRaisesRegex(loop.LoopError, "owner_dispatch_required"):
                    loop.approval(self.root, NOW)
            current_main.assert_not_called()
            plan.assert_not_called()
            with patch.object(loop, "current_gate") as gate:
                self.assertEqual(loop.approval(self.root, NOW)[0], c)
                gate.assert_called_once_with(123, BASE)
            current_main.assert_called_once_with(BASE)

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
    def official_review(self):
        api = "https://api.github.com/repos/AIphaD0c/AIphaD0ctrine"
        return {"id": 6875323236, "number": 58, "state": "open", "repository_url": api, "url": api+"/issues/58",
                "user": {"id": 41898282, "login": "github-actions[bot]", "type": "Bot"},
                "title": "[C4.4] Review c3.musicbrainz.coverage",
                "body": ("<!-- C44-ISSUE:c3.musicbrainz.coverage -->\n<!-- C44-GATE:48101445553 -->\n"
                         "C4.3 validated review decision.\nPriority: P2\nAction: inspect_provider\n"
                         "Gateway run: 48101445553\nManual investigation required. No automatic fix, secret change or merge.")}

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
        data = {"gate_run_id": 123, "issues": [{"finding_id": "c3.musicbrainz.coverage",
                "priority": "P2", "action": "inspect_provider"}]}
        existing = self.official_review()
        created = dict(existing, number=99, id=7000000000, url=existing["url"].replace("/58", "/99"),
                       body=existing["body"].replace("48101445553", "123"))
        for issue in (existing, dict(created, state="closed")):
            gh.reset_mock()
            gh.return_value = [issue]
            self.assertEqual(loop.sync_issues(data), [])
            gh.assert_called_once()
        for change in ({"user": dict(existing["user"], id=123)}, {"user": dict(existing["user"], type="User")},
                       {"title": "other"}, {"url": "https://example.invalid"}, {"id": True}, {"state": "closed"},
                       {"body": existing["body"]+"\nextra"}, {"body": existing["body"].replace("run: 48", "run: 47")},
                       {"pull_request": {}}, {"repository_url": "https://example.invalid"}):
            with self.subTest(change=change):
                gh.reset_mock()
                gh.side_effect = [[dict(existing, **change)], created]
                self.assertEqual(loop.sync_issues(data), [99])
                gh.assert_called_with("/issues", {"title": created["title"], "body": created["body"]}, "POST")
        gh.side_effect = [[], {"number": 99}]
        with self.assertRaisesRegex(loop.LoopError, "invalid_issue_create_response"):
            loop.sync_issues(data)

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



class ObservabilityTests(unittest.TestCase):
    SECRET = "TEST_ONLY_SECRET_SENTINEL"
    REPO = "AIphaD0c/AIphaD0ctrine"
    RUN = completed_run()
    ARTIFACTS = listing_for(SECRET.encode())

    def test_api_unavailable_is_fixed_code_without_retry(self):
        for exc in (subprocess.CalledProcessError(1, ["gh", self.SECRET], stderr=self.SECRET),
                    subprocess.TimeoutExpired(["gh", self.SECRET], 45),
                    OSError(self.SECRET)):
            with self.subTest(error=type(exc).__name__), patch.object(collector.subprocess, "run", side_effect=exc) as run:
                with self.assertRaisesRegex(collector.EvidenceError, "^github_api_unavailable$"):
                    collector.api("repos/example/one")
                run.assert_called_once()

    @patch.object(collector, "api", return_value=b"TEST_ONLY_SECRET_SENTINEL")
    def test_invalid_github_json_is_fixed_code(self, api):
        with self.assertRaisesRegex(collector.EvidenceError, "^github_response_invalid$"):
            collector.json_api("repos/example/one")
        api.assert_called_once()

    def test_failed_artifact_listing_never_downloads(self):
        unavailable = collector.EvidenceError("github_api_unavailable")
        with patch.object(collector, "json_api", side_effect=unavailable) as listing, patch.object(collector, "api") as download:
            with self.assertRaisesRegex(collector.EvidenceError, "^artifact_listing_failed$"):
                collector.artifact_bytes(self.REPO, self.RUN, "c1-link-report", "link-status.json")
            listing.assert_called_once()
            download.assert_not_called()

    def test_artifact_missing_or_invalid_metadata_never_downloads(self):
        for metadata in ({"artifacts": []}, {"artifacts": self.ARTIFACTS["artifacts"]*2},
                         {"artifacts": [{**self.ARTIFACTS["artifacts"][0], "size_in_bytes": -1}]}):
            with self.subTest(metadata=metadata), patch.object(collector, "json_api", return_value=metadata), patch.object(collector, "api") as download:
                with self.assertRaisesRegex(collector.EvidenceError, "^artifact_validation_failed$"):
                    collector.artifact_bytes(self.REPO, self.RUN, "c1-link-report", "link-status.json")
                download.assert_not_called()

    def test_artifact_download_failure_and_invalid_zip_distinguished(self):
        with patch.object(collector, "json_api", return_value=self.ARTIFACTS):
            with patch.object(collector, "api", side_effect=collector.EvidenceError("github_api_unavailable")) as download:
                with self.assertRaisesRegex(collector.EvidenceError, "^artifact_download_failed$"):
                    collector.artifact_bytes(self.REPO, self.RUN, "c1-link-report", "link-status.json")
                download.assert_called_once()
            with patch.object(collector, "api", return_value=self.SECRET.encode()) as download:
                with self.assertRaisesRegex(collector.EvidenceError, "^artifact_validation_failed$"):
                    collector.artifact_bytes(self.REPO, self.RUN, "c1-link-report", "link-status.json")
                download.assert_called_once()

    def test_artifact_success_uses_same_read_endpoints(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("link-status.json", '{"ok": true}')
        with patch.object(collector, "json_api", return_value=listing_for(buf.getvalue())) as listing, patch.object(collector, "api", return_value=buf.getvalue()) as download:
            self.assertEqual(json.loads(collector.artifact_bytes(self.REPO, self.RUN, "c1-link-report", "link-status.json")), {"ok": True})
            listing.assert_called_once_with(f"repos/{self.REPO}/actions/runs/123/artifacts?per_page=100")
            download.assert_called_once_with(f"repos/{self.REPO}/actions/artifacts/55/zip")

    def test_existing_policy_errors_remain_allowlisted(self):
        tree = ast.parse(Path(loop.__file__).read_text(encoding="utf-8"))
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name):
                continue
            index = {"require": 1, "LoopError": 0}.get(call.func.id)
            if index is not None and len(call.args) > index and isinstance(call.args[index], ast.Constant):
                code = call.args[index].value
                self.assertEqual(loop.failure_reason(loop.LoopError(code)), code)

    def test_issues_failure_reports_only_fixed_code_and_never_mutates(self):
        cases = [(collector.EvidenceError(code), code) for code in sorted(collector.EVIDENCE_ERROR_CODES)]
        cases += [(loop.gate.GateError(self.SECRET), "gate_revalidation_failed"),
                  (RuntimeError(self.SECRET), "unexpected_internal_error"),
                  (loop.LoopError(self.SECRET), "unexpected_internal_error"),
                  (collector.EvidenceError(self.SECRET), "unexpected_internal_error"),
                  (loop.LoopError("gate_superseded_or_mismatch"), "gate_superseded_or_mismatch")]
        for exc, code in cases:
            with self.subTest(code=code), patch.object(loop, "plan", side_effect=exc) as plan, patch.object(loop, "sync_issues") as sync, patch.object(loop.governance_policy, "require_eligible"), patch.object(sys, "argv", ["maintenance_loop.py", "issues"]):
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as result:
                    loop.main()
                self.assertEqual(result.exception.code, 1)
                self.assertEqual(out.getvalue(), "C4.4 blocked: "+code+"\n")
                self.assertEqual(err.getvalue(), "")
                self.assertNotIn(self.SECRET, out.getvalue())
                plan.assert_called_once()
                sync.assert_not_called()

    @patch.object(loop.gate.time, "sleep")
    @patch.object(loop.gate, "json_api")
    @patch.object(loop, "artifact_bytes")
    def test_plan_waits_for_current_gate_but_issue_path_stops_immediately(self, read, api, sleep):
        current = dict(completed_run(), event="workflow_run", path=".github/workflows/c4-security.yml")
        previous = dict(current, id=122)
        pending = {"workflow_runs": [previous, dict(current, status="queued", conclusion=None)]}
        api.side_effect = [pending, pending, {"workflow_runs": [previous, current]}]
        with self.assertRaisesRegex(loop.gate.GateError, "upstream_not_ready"):
            loop.get_gate(NOW)
        sleep.assert_not_called()
        read.assert_not_called()
        read.side_effect = collector.EvidenceError("artifact_download_failed")
        with self.assertRaisesRegex(collector.EvidenceError, "artifact_download_failed"):
            loop.get_gate(NOW, wait=True)
        sleep.assert_called_once_with(5)
        read.assert_called_once_with(self.REPO, current, "c43-security-gate", "security-gate.json")

    def test_recomputed_diagnostic_must_still_match_gate_even_for_dry_run(self):
        run = dict(completed_run(), created_at=NOW.isoformat(), updated_at=NOW.isoformat())
        report = {"schema_version": 1, "checked_at_utc": NOW.isoformat(),
                  "status": "no_live_proposals", "decisions": [], "proposal_run_id": 15,
                  "diagnostic_run_id": 11, "execution_authorized": False,
                  "repository_write_authorized": False, "approved_mutations": []}
        current = dict(report, diagnostic_run_id=12)
        with patch.object(loop.gate, "ready_run", return_value=run), \
                patch.object(loop, "artifact_bytes", side_effect=[json.dumps(report), json.dumps(current)]), \
                patch.object(loop.gate, "collect"), patch.object(loop, "load_json", return_value={}), \
                patch.object(loop.gate, "check", return_value=current):
            with self.assertRaisesRegex(loop.LoopError, "gate_superseded_or_mismatch"):
                loop.get_gate(NOW, wait=True)
            self.assertEqual(loop.get_gate(NOW, wait=True)[1], current)

    def test_read_only_plan_report_remains_blocked_and_sanitized(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(loop, "plan", side_effect=collector.EvidenceError("artifact_download_failed")), patch.object(sys, "argv", ["maintenance_loop.py", "plan", "--output", tmp]), patch.dict(os.environ, {}, clear=True), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                loop.main()
            self.assertEqual(result.exception.code, 1)
            report = json.loads((Path(tmp)/"maintenance-plan.json").read_text())
            self.assertEqual(report, {"schema_version": 1, "status": "blocked",
                                     "error": "artifact_download_failed", "candidates": [],
                                     "issues": [], "merge_authorized": False})


class MainRulesTests(unittest.TestCase):
    def rules(self):
        return [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {"type": "pull_request", "parameters": {
                "require_code_owner_review": True,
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
        for key, value in (("required_approving_review_count", 0), ("dismiss_stale_reviews_on_push", False),
                           ("require_code_owner_review", False), ("require_code_owner_review", "true")):
            rules = self.rules()
            rules[2]["parameters"][key] = value
            with self.assertRaises(loop.LoopError):
                loop.enforce_main_rules(rules)
        rules = self.rules()
        del rules[2]["parameters"]["require_code_owner_review"]
        with self.assertRaisesRegex(loop.LoopError, "main_review_rule_missing"):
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
