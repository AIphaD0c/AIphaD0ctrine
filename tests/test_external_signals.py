import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_external_signals as c3

NOW = datetime(2026, 12, 2, tzinfo=timezone.utc)


def rows():
    return {"heat": {"title": "HE@T", "vial": 6, "registered_release_links": []},
            "watch": {"title": "Watch", "vial": 6,
                      "registered_release_links": ["https://soundcloud.com/aipha-d0c/watch"]}}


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
            {"artistName": "AIphaD0c", "trackName": "Heat",
             "trackViewUrl": "https://music.apple.com/fi/song/1", "releaseDate": "2026-01-01"},
            {"artistName": "Other", "trackName": "Watch",
             "trackViewUrl": "https://music.apple.com/fi/song/2"},
            {"artistName": "AIphaD0c", "trackName": "Unknown",
             "trackViewUrl": "https://music.apple.com/fi/song/3"}]}
        found = c3.apple(rows(), "fi")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["signals"], ["heat"])
        self.assertEqual(found[0]["kind"], "catalog_discovery")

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
        self.assertTrue(any(r["status"] == "not_configured" for r in coverage))
        self.assertNotIn("secret", str(coverage))

    @patch.object(c3, "get_json")
    def test_offline_never_calls_network(self, get):
        coverage, found = c3.collect(rows(), set(), NOW, "fake", True)
        get.assert_not_called()
        self.assertEqual(found, [])
        self.assertTrue(all(r["status"] == "offline" for r in coverage))

    def test_rotation_covers_catalog(self):
        sample = {str(i): {"title": str(i)} for i in range(34)}
        seen = set()
        for day in range(5):
            seen.update(target for target, _ in c3.query_plan(sample, NOW + timedelta(days=day)))
        self.assertTrue(set(sample) <= seen)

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

    def test_three_distinct_states(self):
        ev = c3.evidence("https://example.com/a", "brave", "independent_candidate", ["watch"])
        report = c3.report(rows(), [], [ev], [], NOW)
        watch = report["signals"]["watch"]
        self.assertEqual(watch["publication"], "registered_link")
        self.assertEqual(watch["discovery"], "not_observed_this_run")
        self.assertEqual(watch["independent_detection"], "candidate_requires_review")
        self.assertEqual(report["signals"]["heat"]["publication"], "not_registered")


if __name__ == "__main__":
    unittest.main()
