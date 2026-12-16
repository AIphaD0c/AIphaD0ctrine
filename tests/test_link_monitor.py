"""C1 tests use deterministic stubs: no streaming provider is contacted."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_release_links import Target, build_report, load_targets, probe, trusted_url
from sync_c1_issues import issue_body, issue_title, open_link_issues, sync


SC = "https://soundcloud.com/aipha-d0c/sets/first"
YT = "https://youtube.com/@AIphaD0c"
REPO = "AIphaD0c/AIphaD0ctrine"
API = f"https://api.github.com/repos/{REPO}"


def alert(row):
    return {"id": 789, "number": 7, "state": "open", "repository_url": API, "url": API+"/issues/7",
            "user": {"id": 41898282, "login": "github-actions[bot]", "type": "Bot"},
            "title": issue_title(row), "body": issue_body(row, "2026-12-02T05:00:00+00:00")}


class FakeRequests:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, url, method):
        self.calls.append((url, method))
        return self.responses[(url, method)]


class C1Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "_data").mkdir()
        (self.root / "_signals").mkdir()
        (self.root / "_data/artist_platforms.yml").write_text(
            'artist: "AIphaD0c"\nprofiles:\n'
            '  soundcloud: "https://soundcloud.com/aipha-d0c"\n'
            '  youtube: "https://youtube.com/@AIphaD0c"\n', encoding="utf-8"
        )
        (self.root / "_data/vials.yml").write_text(
            f'- number: 1\n  soundcloud_url: "{SC}"\n', encoding="utf-8"
        )
        (self.root / "_signals/first.md").write_text(
            '---\ntitle: "One into two"\nvial: 1\norder: 1\n'
            'layout: signal\nlyrics_status: archived\n---\n\nJust happened.\n',
            encoding="utf-8",
        )

    def test_registered_urls_and_unregistered_slots_are_distinct(self):
        targets, coverage = load_targets(self.root)
        self.assertEqual(len(targets), 3)
        self.assertEqual(coverage["signals"], 1)
        self.assertEqual(coverage["vials"], 1)
        self.assertEqual(coverage["registered_artist_profiles"], 2)
        self.assertEqual(coverage["monitored_artist_profiles"], 2)
        self.assertEqual(coverage["unmonitored_artist_profiles"], 0)
        self.assertEqual(coverage["track_unregistered_soundcloud"], 1)
        self.assertEqual(coverage["track_unregistered_spotify"], 1)
        self.assertEqual(coverage["track_unregistered_apple_music"], 1)

    def test_invalid_provider_url_rejected_by_exact_host(self):
        self.assertTrue(trusted_url(YT, "youtube"))
        self.assertFalse(trusted_url("https://soundcloud.com.attacker.invalid/a", "soundcloud"))
        self.assertFalse(trusted_url("http://soundcloud.com/a", "soundcloud"))
        self.assertFalse(trusted_url("https://example.net/a", "apple_music"))
        self.assertFalse(trusted_url("https://u:pass@soundcloud.com/a", "soundcloud"))
        self.assertFalse(trusted_url("https://127.0.0.1/a", "youtube"))
        (self.root / "_data/vials.yml").write_text(
            '- number: 1\n  soundcloud_url: "https://soundcloud.com.attacker.invalid/a"\n',
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            load_targets(self.root)

    def test_head_404_needs_get_confirmation(self):
        fake = FakeRequests({
            (SC, "HEAD"): (404, ""),
            (SC, "GET"): (200, ""),
        })
        result = probe(SC, "soundcloud", requester=fake)
        self.assertEqual(result["status"], "reachable")
        self.assertEqual(fake.calls, [(SC, "HEAD"), (SC, "GET")])

    def test_both_404_means_candidate_not_immediate_issue(self):
        fake = FakeRequests({
            (SC, "HEAD"): (404, ""),
            (SC, "GET"): (404, ""),
        })
        result = probe(SC, "soundcloud", requester=fake)
        self.assertEqual(result["status"], "not_found")
        target = [Target("vial:1:soundcloud", "vial", "VIAL.1", "soundcloud", SC)]
        first = build_report(target, {"signals": 1, "vials": 1}, None, requester=fake)
        self.assertFalse(first["results"][0]["confirmed_missing"])
        second = build_report(target, {"signals": 1, "vials": 1}, first, requester=fake)
        self.assertTrue(second["results"][0]["confirmed_missing"])

    def test_changed_url_never_inherits_missing_confirmation(self):
        fake = FakeRequests({(SC, "HEAD"): (404, ""), (SC, "GET"): (404, "")})
        target = [Target("vial:1:soundcloud", "vial", "VIAL.1", "soundcloud", SC)]
        previous = {
            "results": [{
                "id": "vial:1:soundcloud", "url": "https://soundcloud.com/old/sets/first",
                "status": "not_found",
            }]
        }
        report = build_report(target, {"signals": 1, "vials": 1}, previous, requester=fake)
        self.assertTrue(report["results"][0]["url_changed"])
        self.assertFalse(report["results"][0]["confirmed_missing"])

    def test_rate_limit_is_not_a_broken_music_link(self):
        fake = FakeRequests({(SC, "HEAD"): (429, "")})
        self.assertEqual(probe(SC, "soundcloud", requester=fake)["status"], "restricted")
        self.assertEqual(fake.calls, [(SC, "HEAD")])

    def test_cross_provider_redirect_is_uncertain(self):
        fake = FakeRequests({(SC, "HEAD"): (302, "http://127.0.0.1/internal")})
        self.assertEqual(probe(SC, "soundcloud", requester=fake)["status"], "uncertain")
        self.assertEqual(fake.calls, [(SC, "HEAD")])

    def test_in_provider_redirect_is_reachable(self):
        nxt = "https://www.soundcloud.com/aipha-d0c/sets/first"
        fake = FakeRequests({(SC, "HEAD"): (302, nxt), (nxt, "HEAD"): (200, "")})
        res = probe(SC, "soundcloud", requester=fake)
        self.assertEqual(res["status"], "reachable")
        self.assertEqual(res["final_url"], nxt)

    def test_issue_reconciliation_is_nondestructive_and_idempotent(self):
        row = dict(id="vial:1:soundcloud", scope="vial", name="VIAL.1",
                   platform="soundcloud", url=SC, status="not_found",
                   http_status=404, confirmed_missing=True)
        report = dict(schema_version=1, mode="live", checked_at_utc="2026-12-02T05:00:00+00:00",
                      results=[row])
        actions = sync(report, {}, repo="", token="", dry_run=True)
        self.assertEqual(actions, ["CREATE issue: vial:1:soundcloud"])
        existing = {row["id"]: alert(row)}
        actions = sync(report, existing, repo="", token="", dry_run=True)
        self.assertEqual(actions, ["Already tracked: vial:1:soundcloud (#7)"])
        row["status"] = "restricted"
        self.assertEqual(sync(report, existing, repo="", token="", dry_run=True), [])
        row["status"] = "reachable"
        self.assertEqual(sync(report, existing, repo="", token="", dry_run=True),
                         ["CLOSE recovered issue: vial:1:soundcloud (#7)"])

    @patch("sync_c1_issues.api_request")
    def test_foreign_or_changed_alert_cannot_hide_or_close(self, api):
        row = dict(id="signal:first:apple_music", scope="signal", name="One into two", platform="apple_music",
                   url="https://music.apple.com/fi/song/123", status="not_found", http_status=410, confirmed_missing=True)
        issue = alert(row)
        for change in ({"user": dict(issue["user"], id=1)}, {"user": None}, {"pull_request": {}},
                       {"title": "other"}, {"body": issue["body"]+"\nextra"}, {"id": False},
                       {"url": API+"/issues/8"}, {"repository_url": API+"-other"}, {"state": "closed"},
                       {"body": issue["body"].replace("song/123", "song/456")}):
            with self.subTest(change=change):
                foreign = dict(issue, **change)
                api.return_value = [foreign]
                self.assertEqual(open_link_issues(REPO, "test", [row]), {})
                api.reset_mock()
                existing = {row["id"]: foreign}
                self.assertEqual(sync({"results": [row]}, existing, repo=REPO, token="", dry_run=True),
                                 ["CREATE issue: "+row["id"]])
                self.assertEqual(sync({"results": [dict(row, status="reachable")]}, existing,
                                      repo=REPO, token="test", dry_run=False), [])
                api.assert_not_called()

    @patch("sync_c1_issues.api_request")
    def test_refresh_before_closing_pins_issue_id(self, api):
        row = dict(id="vial:1:soundcloud", scope="vial", name="VIAL.1", platform="soundcloud", url=SC,
                   status="reachable", http_status=200)
        issue = alert(dict(row, http_status=404))
        api.return_value = [issue]
        existing = open_link_issues(REPO, "test", [row])
        for change in ({"id": 1000}, {"number": 8, "url": API+"/issues/8"}, {"state": "closed"},
                       {"user": dict(issue["user"], id=123)}, {"body": issue["body"]+"\nextra"}):
            api.reset_mock()
            api.return_value = dict(issue, **change)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "changed before recovery"):
                sync({"results": [row]}, existing, repo=REPO, token="test", dry_run=False)
            api.assert_called_once_with(REPO, "test", "/issues/7")
        api.reset_mock()
        api.return_value = issue
        sync({"results": [row]}, existing, repo=REPO, token="test", dry_run=False)
        self.assertEqual(api.call_count, 2)
        api.assert_called_with(REPO, "test", "/issues/7", method="PATCH",
                               payload={"state": "closed", "state_reason": "completed"})

    def test_offline_never_probes_external_services(self):
        target = [Target("vial:1:soundcloud", "vial", "VIAL.1", "soundcloud", SC)]
        report = build_report(target, {"signals": 1, "vials": 1}, None, offline=True)
        self.assertEqual(report["mode"], "offline")
        self.assertEqual(report["results"][0]["status"], "not_checked")
        self.assertEqual(report["summary"]["confirmed_missing"], 0)


if __name__ == "__main__":
    unittest.main()
