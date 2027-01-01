import copy
import json
import io
import sys
from urllib.error import HTTPError
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_external_signals as c3
from apple_identity import validate_apple_registry

NOW = datetime(2026, 12, 2, tzinfo=timezone.utc)


def rows():
    return {"heat": {"title": "HE@T", "vial": 6, "registered_release_links": []},
            "watch": {"title": "Watch", "vial": 6,
                      "registered_release_links": ["https://soundcloud.com/aipha-d0c/watch"]}}


class RecordingIdentity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.rows, _ = c3.catalog(root)
        # Historical H6 is an independent fixture, never a runtime patch source.
        cls.h6 = json.loads((root / "docs/H6_cross_platform_map.json").read_text())

    def observed(self, items, country="fi", rows=None):
        with patch.object(c3, "get_json", return_value={"results": items}) as get:
            result = c3.apple(self.rows if rows is None else rows, country)
        get.assert_called_once()
        return result

    @staticmethod
    def track(title, tid, album=None, country="fi"):
        path = f"album/title/{album}?i={tid}&uo=4" if album else f"song/title/{tid}"
        return {"artistId": 6777230412, "artistName": "AIphaD0c", "trackName": title,
                "trackId": tid, "trackViewUrl": f"https://music.apple.com/{country}/{path}"}

    def test_operator_titles_do_not_collapse(self):
        for title, expected in (("t=0", ["t-0"]), ("Ｔ → ０", ["t-to-0"]),
                                ("t<0", []), ("t0", []), ("t 0", [])):
            with self.subTest(title=title):
                self.assertEqual(c3.matches(title, self.rows), expected)
        self.assertEqual(c3.matches("Heat", {**rows(), "other": {"title": "HEAT"}}), [])

    def test_all_reviewed_apple_recordings_in_isolation_and_together(self):
        import maintenance_loop
        cases = [(r["key"], r["platforms"]["apple_music"]) for r in self.h6["records"]
                 if "apple_music" in r["platforms"]]
        self.assertEqual(len(cases), 28)
        for country in ("fi", "us"):
            items = []
            for key, source in cases:
                tid = int(source["url"].split("/")[-1])
                item = self.track(source["title"], tid, country=country)
                items.append(item)
                with self.subTest(key=key, country=country):
                    entry, = self.observed([item], country)
                    if key.startswith("signal:"):
                        self.assertEqual(entry["signals"], [key.split(":")[1]])
                        self.assertEqual(entry["kind"], "catalog_discovery")
                    else:
                        self.assertEqual(entry["signals"], [])
                        self.assertEqual(entry["kind"], "catalog_variant")
                        self.assertEqual(entry["recording_key"], key)
            found = self.observed(items, country)
            self.assertEqual(len(found), 28)
            report = c3.report(copy.deepcopy(self.rows), [], found, [], NOW)
            eligible = maintenance_loop.apple_rows(report)
            self.assertEqual(len(eligible), 18)
            self.assertTrue(all(len(ids) == 1 for ids in eligible.values()))
            self.assertIn("6784344573", eligible["aiphad0c"])

    def test_live_alone_never_marks_a_canonical_signal_observed(self):
        import maintenance_loop
        items = [self.track(t, tid, 6818471812) for t, tid in [
            ("t<0", 6818471815), ("t=0", 6818472057), ("T → 0", 6818472061),
            ("CxC", 6818472063), ("Heat Without Heirs", 6818472060)]]
        for item in items:
            with self.subTest(tid=item["trackId"]):
                found = self.observed([item])
                self.assertEqual(len(found), 1)
                report = c3.report(copy.deepcopy(self.rows), [], found, [], NOW)
                self.assertTrue(all(s["discovery"] == "not_observed_this_run"
                                    for s in report["signals"].values()))
                self.assertEqual(maintenance_loop.apple_rows(report), {})

    def test_recording_conflicts_fail_closed(self):
        original = self.track("t=0", 6777230647, 6777230646)
        for item in [
            dict(original, trackName="T → 0"), dict(original, trackId=6790744989),
            dict(original, kind="music-video"), dict(original, wrapperType="collection"),
            self.track("50me again", 6842369131, 6809206635),
            dict(original, trackId="6777230647"), dict(original, trackId=True),
            dict(original, collectionId=6818471812),
            dict(original, trackViewUrl=original["trackViewUrl"] + "&i=6790744989"),
            dict(original, trackViewUrl="https://example.com/fi/song/title/6777230647"),
            self.track("t=0", 6777230647, 6818471812), self.track("t=0", 999),
            self.track("t<0", 6777230647), self.track("CxC", 6818472063, 6809206635),
            self.track("Dummy matter", 999), self.track("Sugar Cane", 999),
            self.track("Watch", 999, 6818471812), self.track("Watch", 999, country="us"),
            self.track("Watch", 6818472063), self.track("Watch", 6809206638),
        ]:
            with self.subTest(item=item):
                self.assertEqual(self.observed([item]), [])
        collision = copy.deepcopy(self.rows)
        collision["t-to-0"]["registered_release_links"].append(original["trackViewUrl"])
        self.assertEqual(self.observed([original], rows=collision), [])

    def test_conflicting_new_track_withheld_across_storefronts(self):
        import maintenance_loop
        for country in ("fi", "us"):
            found = self.observed([self.track("Watch", 999)])
            found += self.observed([self.track("Micropenem", 999, country=country)], country)
            report = c3.report(copy.deepcopy(self.rows), [], found, [], NOW)
            self.assertEqual(report["apple_conflicting_track_ids"], 1)
            self.assertEqual(report["observations"], [])
            self.assertEqual(maintenance_loop.apple_rows(report), {})

    def test_new_and_existing_vial6_tracks(self):
        found = self.observed([self.track("50me again", 6842369131, 6842368885),
                               self.track("Watch", 6842369133, 6842368885)])
        self.assertEqual([x["signals"] for x in found], [["50me-again"], ["watch"]])

    def test_musicbrainz_cannot_borrow_apple_identity(self):
        titles = ["t<0", "t=0", "T → 0", "CxC", "Dummy matter", "Watch", "Heat"]
        records = [{"artist-credit": [{"name": "AIphaD0c"}], "title": t,
                    "id": f"00000000-0000-0000-0000-{i:012d}"} for i, t in enumerate(titles)]
        with patch.object(c3, "get_json", return_value={"recordings": records}):
            self.assertEqual([e["signals"] for e in c3.musicbrainz(self.rows)],
                             [["watch"], ["heat"]])


class ExternalSignals(unittest.TestCase):
    def test_identity_and_title(self):
        self.assertTrue(c3.has_artist("Review: AIphaD0ctrine"))
        self.assertTrue(c3.has_artist("aipha-d0c"))
        self.assertFalse(c3.has_artist("notAIphaD0c"))
        self.assertEqual(c3.matches("Heat", rows()), ["heat"])
        self.assertEqual(c3.matches("Watch again", rows()), [])

    def test_urls_and_secrets(self):
        self.assertEqual(c3.canonical_url("https://example.com/a/?utm_source=x&id=3#x"),
                         "https://example.com/a?id=3")
        self.assertIsNone(c3.canonical_url("https://example.com/?token=secret"))
        self.assertIsNone(c3.canonical_url("javascript:alert(1)"))
        self.assertIsNone(c3.canonical_url("https://user:pass@example.com/"))
        self.assertIsNone(c3.canonical_url("https://example.com:8888/"))

    def test_classifier(self):
        examples = [
            ("https://aiphad0c.github.io/AIphaD0ctrine/", "AIphaD0c", "", "owned_discovery"),
            ("https://soundcloud.com/aipha-d0c/watch", "AIphaD0c Watch", "", "owned_discovery"),
            ("https://open.spotify.com/track/1", "AIphaD0c", "", "platform_discovery"),
            ("https://open.spotify.com/playlist/1", "AIphaD0c", "", "playlist_candidate"),
            ("https://example.com/review", "AIphaD0c review", "", "independent_candidate"),
            ("https://example.com/ad", "AIphaD0c", "buy streams", None),
            ("https://example.com/watch", "Watch", "Unrelated artist", None),
        ]
        for url, title, description, expected in examples:
            with self.subTest(url=url):
                self.assertEqual(c3.classify_web(url, title, description, set()), expected)

    @patch.object(c3, "get_json")
    def test_apple_exact_artist_and_song(self, get):
        get.return_value = {"results": [
            {"artistId": 6777230412, "artistName": "AIphaD0c", "trackName": "Heat",
             "trackViewUrl": "https://music.apple.com/fi/song/1", "releaseDate": "2026-01-01"},
            {"artistId": 6777230412, "artistName": "Other", "trackName": "Watch",
             "trackViewUrl": "https://music.apple.com/fi/song/2"},
            {"artistId": 6777230412, "artistName": "AIphaD0c", "trackName": "Unknown",
             "trackViewUrl": "https://music.apple.com/fi/song/3"}]}
        found = c3.apple(rows(), "fi")
        get.assert_called_once()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["signals"], ["heat"])
        self.assertEqual(found[0]["kind"], "catalog_discovery")
        report = c3.report(rows(), [], found, [], NOW)
        artist_id = report["observations"][0]["evidence"][0]["apple_artist_id"]
        self.assertIs(type(artist_id), int)
        self.assertEqual(artist_id, 6777230412)

    @patch.object(c3, "get_json")
    def test_apple_matching_name_and_title_require_exact_integer_artist_id(self, get):
        track = {"artistName": "AIphaD0c", "trackName": "Heat",
                 "trackViewUrl": "https://music.apple.com/us/song/1"}
        invalid = [6777230413, "6777230412", 6777230412.0, True, None]
        get.return_value = {"results": [track] + [dict(track, artistId=x) for x in invalid]}
        self.assertEqual(c3.apple(rows(), "us"), [])
        get.assert_called_once()

    @patch.object(c3, "urlopen")
    def test_ambiguous_artist_id_is_not_evidence(self, request):
        body = b'{"results":[{"artistId":42,"artistId":6777230412}]}'
        request.return_value = io.BytesIO(body)
        with self.assertRaisesRegex(ValueError, "ambiguous JSON"):
            c3.apple(rows(), "fi")

    def test_apple_registry_requires_attested_public_artist_id(self):
        self.assertTrue(validate_apple_registry(Path(__file__).resolve().parents[1]))
        url = "https://music.apple.com/fi/artist/aiphad0c/6777230412"
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "_data/artist_platforms.yml"
            path.parent.mkdir()
            self.assertFalse(validate_apple_registry(root))
            for artist, profile, status, expected in [
                ("AIphaD0c", url, "carbon_attested", True),
                ("AIphaD0c", url + "/", "independently_verified", True),
                ("Other", url, "carbon_attested", False),
                ("AIphaD0c", url + "1", "carbon_attested", False),
                ("AIphaD0c", url.replace("/artist/", "/album/"), "carbon_attested", False),
                ("AIphaD0c", url.replace("music.apple.com", "example.com"), "carbon_attested", False),
                ("AIphaD0c", url, "registered_in_source", False),
            ]:
                with self.subTest(artist=artist, profile=profile, status=status):
                    registry = {"artist": artist, "profiles": {"apple_music": profile},
                                "profile_evidence": {"apple_music": {"status": status}}}
                    path.write_text(yaml.safe_dump(registry), encoding="utf-8")
                    self.assertIs(validate_apple_registry(root), expected)
            for content in ("", "[", "profiles: {}", "profiles: []"):
                path.write_text(content, encoding="utf-8")
                self.assertFalse(validate_apple_registry(root))

    @patch.object(c3, "collect")
    @patch.object(c3.brave_budget, "claim")
    def test_missing_apple_registry_stops_cli_before_collection(self, claim, collect):
        with TemporaryDirectory() as folder:
            for flags in ([], ["--offline"]):
                with patch.object(sys, "argv", ["c3", "--source", folder] + flags):
                    with self.assertRaisesRegex(ValueError, "Apple artist identity"):
                        c3.main()
        claim.assert_not_called()
        collect.assert_not_called()

    @patch.object(c3, "get_json")
    def test_web_does_not_infer_track_from_query(self, get):
        get.return_value = {"web": {"results": [{"url": "https://example.com/review",
            "title": "AIphaD0c interview", "description": "Artist profile"}]}}
        found = c3.brave("query", "watch", rows(), set(), "fake")
        self.assertEqual(found[0]["signals"], [])
        self.assertEqual(found[0]["kind"], "independent_candidate")

    @patch.object(c3, "get_json", side_effect=RuntimeError("secret"))
    def test_unavailable_not_zero(self, get):
        coverage, found = c3.collect(rows(), set(), NOW)
        self.assertEqual(found, [])
        self.assertEqual(sum(r["status"] == "unavailable" for r in coverage), 3)
        self.assertTrue(any(r["status"] == "skipped_policy" for r in coverage))
        self.assertNotIn("secret", str(coverage))

    @patch.object(c3, "get_json")
    def test_offline_never_calls_network(self, get):
        coverage, found = c3.collect(rows(), set(), NOW, "fake", True)
        get.assert_not_called()
        self.assertEqual(found, [])
        self.assertTrue(all(r["status"] == "offline" for r in coverage))

    def test_http_diagnostics_do_not_leak_response(self):
        exc = HTTPError("https://example.com/?token=secret", 422, "secret", {},
                        io.BytesIO(b'{"error":{"code":"SUBSCRIPTION_TOKEN_INVALID","detail":"secret"}}'))
        self.assertEqual(c3.safe_http_diagnostic(exc, "brave"),
                         {"http_status": 422, "api_error_code": "SUBSCRIPTION_TOKEN_INVALID"})
        exc = HTTPError("https://example.com", 429, "secret", {},
                        io.BytesIO(b'{"error":{"code":"secret","detail":"secret"}}'))
        self.assertEqual(c3.safe_http_diagnostic(exc, "brave"), {"http_status": 429})

    def test_rotation_covers_catalog(self):
        sample = {str(i): {"title": str(i)} for i in range(34)}
        seen = set()
        languages = set()
        for day in range(3):
            plan = c3.query_plan(sample, NOW + timedelta(days=day))
            self.assertEqual(len(plan), 25)
            self.assertEqual(len(set(plan)), 25)
            self.assertEqual(sum(lang == "en" for _, _, lang in plan), 20)
            languages.update(lang for _, _, lang in plan if lang != "en")
            if day < 2:
                seen.update(target for target, _, _ in plan)
        self.assertTrue(set(sample) <= seen)
        self.assertEqual(languages, set(c3.BRAVE_LANGUAGES))
        self.assertEqual(len(languages), 15)

    @patch.object(c3, "get_json")
    def test_brave_parameters(self, get):
        get.return_value = {"web": {"results": []}}
        c3.brave('"AIphaD0c"', c3.ARTIST, rows(), set(), "fake", "de")
        params = get.call_args.args[1]
        self.assertEqual(params["country"], "ALL")
        self.assertEqual(params["search_lang"], "de")
        self.assertEqual(params["count"], 20)
        self.assertEqual(params["spellcheck"], "false")
        self.assertEqual(params["result_filter"], "web")
        self.assertEqual(params["extra_snippets"], "false")

    @patch.object(c3, "get_json")
    def test_offline_full_catalog_budget(self, get):
        sample = {str(i): {"title": str(i)} for i in range(34)}
        coverage, found = c3.collect(sample, set(), NOW, "fake", True)
        get.assert_not_called()
        self.assertEqual(found, [])
        self.assertEqual(len(coverage), 28)
        self.assertEqual(sum(x["provider"] == "brave" for x in coverage), 25)
        self.assertTrue(all(x["country"] == "ALL" for x in coverage
                            if x["provider"] == "brave"))

    @patch.object(c3, "brave")
    @patch.object(c3, "get_json")
    def test_i2_no_brave_even_with_key_or_any_event(self, get, brave):
        get.return_value = {"results": [], "recordings": []}
        for event in ("push", "schedule", "workflow_dispatch", None):
            with self.subTest(event=event):
                coverage, found = c3.collect(rows(), set(), NOW, "fake", event=event)
                brave.assert_not_called()
                self.assertEqual(len([r for r in coverage if r["provider"] != "brave"]), 3)
                self.assertTrue(all(r["status"] == "skipped_policy"
                                    for r in coverage if r["provider"] == "brave"))
                result = c3.report(rows(), coverage, found, [], NOW)
                self.assertEqual(result["brave_execution"]["attempts"], 0)
                self.assertEqual(result["brave_execution"]["reason"],
                                 "push_catalog_only" if event == "push" else "awaiting_budget_guard")
                self.assertIn("Current matches/candidates: not measured", c3.render(result))
                self.assertNotIn("Brave unique matched URLs (this run only)", c3.render(result))
        self.assertEqual(get.call_count, 12)

    def test_i2_deduplicate_actual_parameters_not_language(self):
        plan = [("a", '"same"', "en"), ("b", '"same"', "en"),
                ("c", '"same"', "fi"), ("d", '"different"', "en")]
        self.assertEqual([x[-1] for x in c3.deduplicated_plan(plan)],
                         [False, True, False, False])

    @patch.object(c3, "get_json", return_value={"results": [], "recordings": []})
    def test_i2_history_preserves_original_time_and_never_copies_payload(self, get):
        from brave_efficiency import last_complete_observation
        previous = {"schema_version": 2, "checked_at_utc": (NOW-timedelta(days=1)).isoformat(),
                    "signals": rows(),
                    "coverage": [{"provider": "brave", "status": "ok"} for _ in range(10)],
                    "brave_summary": {"individual_results_retained": False,
                                      "unique_matched_urls": 2, "candidate_urls": 1,
                                      "class_counts": {"owned_discovery": 1, "platform_discovery": 0,
                                                       "independent_candidate": 1, "playlist_candidate": 0},
                                      "untrusted": "https://example.com/secret"}}
        coverage, found = c3.collect(rows(), set(), NOW, event="push")
        first = c3.report(rows(), coverage, found, [], NOW, previous)
        self.assertEqual(first["last_brave_observation"]["queries_ok"], 10)
        self.assertNotIn("secret", str(first["last_brave_observation"]))
        later = c3.report(rows(), coverage, found, [], NOW+timedelta(days=1), first)
        self.assertEqual(later["last_brave_observation"], first["last_brave_observation"])
        previous["coverage"][0]["status"] = "unavailable"
        self.assertIsNone(last_complete_observation(previous, NOW))
        previous["coverage"][0]["status"] = "ok"
        previous["checked_at_utc"] = NOW.isoformat()
        self.assertIsNone(last_complete_observation(previous, NOW))
        first["last_brave_observation"]["queries_ok"] = 26
        self.assertIsNone(last_complete_observation(first, NOW+timedelta(days=1)))

    @patch.object(c3.time, "sleep")
    @patch.object(c3, "brave", return_value=[])
    @patch.object(c3, "get_json", return_value={"results": [], "recordings": []})
    def test_i3_reserved_calls_only_and_catalogues_continue(self, get, brave, sleep):
        from brave_budget import Permit
        permit = Permit({"day": NOW.date().isoformat(), "reserved": 4,
                         "reserved_at_utc": NOW.isoformat(),
                         "expires_at_utc": (NOW+timedelta(minutes=10)).isoformat()})
        coverage, _ = c3.collect(rows(), set(), NOW, "fake", event="schedule",
                                 permit=permit, clock=lambda: NOW)
        self.assertEqual(brave.call_count, 4)
        self.assertEqual(permit.attempts, 4)
        self.assertEqual(get.call_count, 3)
        self.assertEqual(sum(r["status"] == "ok" for r in coverage), 7)
        self.assertTrue(any(r.get("skip_reason") == "reserved_limit" for r in coverage))
        brave.reset_mock()
        c3.collect(rows(), set(), NOW, "fake", event="push", permit=permit, clock=lambda: NOW)
        brave.assert_not_called()

    @patch.object(c3, "brave", side_effect=RuntimeError("secret"))
    @patch.object(c3, "get_json", return_value={"results": [], "recordings": []})
    def test_i3_first_failure_stops_remaining_reserved_calls(self, get, brave):
        from brave_budget import Permit
        permit = Permit({"day": NOW.date().isoformat(), "reserved": 4,
                         "reserved_at_utc": NOW.isoformat(),
                         "expires_at_utc": (NOW+timedelta(minutes=10)).isoformat()})
        coverage, _ = c3.collect(rows(), set(), NOW, "fake", event="schedule",
                                 permit=permit, clock=lambda: NOW)
        brave.assert_called_once()
        self.assertEqual(permit.attempts, 1)
        self.assertEqual(permit.limit, 4)
        self.assertEqual(get.call_count, 3)
        self.assertEqual(sum(r.get("skip_reason") == "provider_stop" for r in coverage), 3)
        self.assertNotIn("secret", str(coverage))

    def test_i3_release_plan_all_eight_vial6_after_broad_prefix(self):
        release = datetime(2026, 12, 18, 10, 1, tzinfo=timezone.utc)
        sample = {str(i): {"title": str(i), "vial": 6 if i >= 26 else 5}
                  for i in range(34)}
        plan = c3.query_plan(sample, release, budgeted=True)
        self.assertEqual(len(plan), 25)
        self.assertEqual({r[0] for r in plan[3:11]}, {str(i) for i in range(26, 34)})

    def test_dedup_and_baseline_survive_empty_run(self):
        ev = c3.evidence("https://example.com/a?utm_source=x", "brave",
                         "independent_candidate", ["watch"])
        first, ledger = c3.merge_observations([ev, ev], [], "2026-12-02")
        self.assertEqual(len(first), 1)
        self.assertEqual(len(first[0]["evidence"]), 1)
        self.assertTrue(first[0]["new"])
        _, ledger = c3.merge_observations([], ledger, "2026-12-03")
        again, _ = c3.merge_observations([ev], ledger, "2026-12-04")
        self.assertFalse(again[0]["new"])
        self.assertEqual(again[0]["first_seen"], "2026-12-02")

    def test_three_distinct_states_and_transient_brave_results(self):
        ev = c3.evidence("https://example.com/a", "brave", "independent_candidate",
                         ["watch"], "2026-12-01")
        cat = c3.evidence("https://music.apple.com/fi/song/1", "apple-fi",
                          "catalog_discovery", ["watch"])
        report = c3.report(rows(), [], [ev, ev, cat], [], NOW)
        watch = report["signals"]["watch"]
        self.assertEqual(watch["publication"], "registered_link")
        self.assertEqual(watch["discovery"], "observed")
        self.assertEqual(watch["independent_detection"], "not_verified")
        self.assertEqual(report["signals"]["heat"]["publication"], "not_registered")
        self.assertEqual(report["brave_summary"]["unique_matched_urls"], 1)
        self.assertEqual(report["brave_summary"]["candidate_urls"], 1)
        self.assertEqual(report["brave_summary"]["class_counts"], {
            "owned_discovery": 0, "platform_discovery": 0,
            "independent_candidate": 1, "playlist_candidate": 0})
        self.assertFalse(report["brave_summary"]["individual_results_retained"])
        self.assertNotIn("https://example.com/a", str(report))
        self.assertNotIn("2026-12-01", str(report))
        self.assertEqual(len(report["ledger"]), 1)
        self.assertEqual(len(report["observations"]), 1)
        self.assertNotIn("https://example.com/a", c3.render(report))


if __name__ == "__main__":
    unittest.main()
