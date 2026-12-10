"""G2 offline link and classification regression tests."""
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from validate_platform_connectivity import connectivity_errors
from observe_external_signals import catalog, classify_web, canonical_url


class PlatformConnectivityTests(unittest.TestCase):
    def setUp(self):
        self.data = yaml.safe_load((ROOT / "_data/artist_platforms.yml").read_text())

    def test_exact_rendered_anchors(self):
        expected = dict(self.data["profiles"])
        anchors = [f'<li><a data-platform="{k}" href="{v}">{k}</a></li>'
                   for k, v in expected.items()]
        def html(items):
            return '<ul id="artist-platform-links">' + "".join(items) + '</ul>'
        self.assertEqual(connectivity_errors(html(anchors), self.data), [])
        self.assertTrue(connectivity_errors(html(anchors[:-1]), self.data))
        self.assertTrue(connectivity_errors(html(anchors + anchors[:1]), self.data))
        self.assertTrue(connectivity_errors(html(anchors + [
            f'<li><a data-platform="github" href="{self.data["repository"]}">github</a></li>'
        ]), self.data))
        self.assertTrue(connectivity_errors(html(anchors).replace(
            self.data["profiles"]["soundcloud"], "https://example.invalid/a"), self.data))

    def test_owned_sources_and_aliases(self):
        _, own = catalog(ROOT)
        for url in (
            self.data["profiles"]["instagram"],
            "https://instagram.com/aiphad0c/reels/",
            "https://music.apple.com/us/artist/aiphad0c/6777230412",
            "https://music.apple.com/us/album/peta-fab/6818471812",
            "https://www.youtube.com/watch?v=EaEXF8k1bgE",
            "https://youtu.be/AftiRNltZ4c",
            "https://youtube.com/playlist?list=PLGK7iazsRD58",
            "https://youtu.be/uQvqLIznN5U",
        ):
            with self.subTest(url=url):
                self.assertEqual(classify_web(url, "AIphaD0c", "", own), "owned_discovery")

    def test_no_false_ownership(self):
        _, own = catalog(ROOT)
        for url in (
            "https://www.instagram.com/aiphad0c_other/",
            "https://www.instagram.com/p/ABC/",
            "https://soundcloud.com/aipha-d0c-other",
            "https://youtube.com/@AIphaD0c-other",
            "https://music.apple.com/us/album/peta-fab/6818471812?i=123",
            "https://open.spotify.com/playlist/other",
        ):
            with self.subTest(url=url):
                self.assertNotEqual(classify_web(url, "AIphaD0c", "", own), "owned_discovery")
        self.assertEqual(classify_web("https://open.spotify.com/playlist/other", "AIphaD0c", "", own),
                         "playlist_candidate")
        self.assertEqual(classify_web("https://example.com/review", "AIphaD0c", "", own),
                         "independent_candidate")

    def test_scheduled_video_excluded(self):
        from datetime import datetime, timezone
        from validate_video_catalog import collect_records
        records, _, errors = collect_records(ROOT, datetime.now(timezone.utc))
        self.assertEqual(errors, [])
        approved = {r["video_id"] for r in records.values()}
        _, own = catalog(ROOT)
        for source in (ROOT / "_signals").glob("*.md"):
            from validate_catalog import FM_RE
            meta = yaml.safe_load(FM_RE.match(source.read_text(encoding="utf-8")).group(1))
            if meta.get("youtube_publish_at"):
                url = canonical_url("https://www.youtube.com/watch?v=" + meta["youtube_video_id"])
                self.assertEqual(url in own, meta["youtube_video_id"] in approved)


if __name__ == "__main__":
    unittest.main()
