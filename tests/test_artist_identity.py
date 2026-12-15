"""G1 regression tests, entirely offline."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from validate_artist_identity import (  # noqa: E402
    ARTIST, ARTIST_ID, HOME, public_profile_url, registry_errors, rendered_errors,
)
from check_release_links import load_targets  # noqa: E402
from observe_external_signals import catalog, canonical_url  # noqa: E402


class ArtistIdentityTests(unittest.TestCase):
    def setUp(self):
        self.data = yaml.safe_load((ROOT / "_data/artist_platforms.yml").read_text(encoding="utf-8"))

    def test_current_registry(self):
        self.assertEqual(registry_errors(self.data), [])
        self.assertEqual(set(self.data["profiles"]),
                         {"soundcloud", "youtube", "instagram", "spotify", "apple_music"})
        self.assertNotIn(self.data["repository"], self.data["profiles"].values())

    def test_reject_unsafe_or_non_artist_urls(self):
        for platform, url in (
            ("spotify", "https://open.spotify.com/track/31WwejLoi7N4CS5YKf4Kl3"),
            ("spotify", "https://open.spotify.com/artist/31WwejLoi7N4CS5YKf4Kl3?si=x"),
            ("spotify", "https://open.spotify.com.evil.invalid/artist/31WwejLoi7N4CS5YKf4Kl3"),
            ("apple_music", "https://music.apple.com/fi/album/aiphad0c/6777230412"),
            ("instagram", "https://www.instagram.com/aiphad0c/#private"),
            ("youtube", "https://youtube.com/watch?v=example"),
            ("soundcloud", "https://user@soundcloud.com/aipha-d0c"),
            ("soundcloud", "http://soundcloud.com/aipha-d0c"),
            ("github", "https://github.com/AIphaD0c/AIphaD0ctrine"),
        ):
            with self.subTest(platform=platform, url=url):
                self.assertFalse(public_profile_url(platform, url))

    def test_missing_and_unknown_evidence_fail_closed(self):
        for change in ("missing", "unknown", "bad_date", "wrong_id", "extra"):
            data = copy.deepcopy(self.data)
            if change == "missing":
                del data["profile_evidence"]["instagram"]
            elif change == "unknown":
                data["profile_evidence"]["spotify"]["status"] = "unverified"
            elif change == "bad_date":
                data["profile_evidence"]["spotify"]["observed_on"] = "yesterday"
            elif change == "wrong_id":
                data["artist_id"] = HOME + "#other"
            else:
                data["personal_profile"] = "unexpected"
            with self.subTest(change=change):
                self.assertTrue(registry_errors(data))

    def test_c1_scope_unchanged_and_c3_recognises_owned_profiles(self):
        targets, _ = load_targets(ROOT)
        self.assertEqual({t.id for t in targets if t.scope == "artist"},
                         {"artist:soundcloud", "artist:youtube"})
        data = copy.deepcopy(self.data)
        data["c1_monitored_profiles"].append("spotify")
        self.assertTrue(registry_errors(data))
        _, own = catalog(ROOT)
        self.assertTrue({canonical_url(u) for u in self.data["profiles"].values()} <= own)

    def test_rendered_graph_and_failure_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            built = Path(tmp)
            page = built / "signals/first/index.html"
            page.parent.mkdir(parents=True)
            artist = {"@id": ARTIST_ID, "@type": "MusicGroup", "name": ARTIST}
            home = {"@context": "https://schema.org", **artist, "url": HOME, "genre": "Rock",
                    "sameAs": list(self.data["profiles"].values())}
            record = {"@type": "MusicRecording", "byArtist": artist}
            def write(path, obj):
                path.write_text('<script type="application/ld+json">'
                                + json.dumps(obj) + '</script>', encoding="utf-8")
            write(built / "index.html", home)
            write(page, record)
            signals = [{"slug": "first"}]
            self.assertEqual(rendered_errors(built, self.data["profiles"], signals), [])
            home["sameAs"].append(self.data["repository"])
            write(built / "index.html", home)
            self.assertTrue(rendered_errors(built, self.data["profiles"], signals))
            home["sameAs"].pop()
            write(built / "index.html", home)
            record["byArtist"] = {"name": ARTIST}
            write(page, record)
            self.assertTrue(rendered_errors(built, self.data["profiles"], signals))
            page.write_text('<script type="application/ld+json">{bad}</script>', encoding="utf-8")
            self.assertTrue(rendered_errors(built, self.data["profiles"], signals))


if __name__ == "__main__":
    unittest.main()
