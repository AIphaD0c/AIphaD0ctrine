"""C2 deterministic audit regression tests; no external web requests."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_discoverability import audit_index, audit_head, audit_search_application  # noqa: E402

ROOT_URL = "https://aiphad0c.github.io/AIphaD0ctrine/"
SONG_URL = ROOT_URL + "signals/muscle-fatness/"


def head(canonical: str = SONG_URL, *, noindex: bool = False,
         description: bool = True, cover: bool = True) -> str:
    robots = '<meta name="robots" content="noindex, follow">' if noindex else ""
    desc = ('<meta name="description" content="AIphaD0c VIAL.6 lyrics.">'
            '<meta property="og:description" content="AIphaD0c VIAL.6 lyrics.">'
            if description else "")
    art = ('<meta property="og:image" '
           'content="https://aiphad0c.github.io/AIphaD0ctrine/assets/images/VIAL6.webp">'
           if cover else "")
    return ('<!doctype html><html lang="en"><head><title>Muscle &amp; Fatness</title>'
            + '<meta property="og:title" content="Muscle &amp; Fatness">'
            + '<link rel="canonical" href="' + canonical + '">'
            + desc + robots + art + '</head><body></body></html>')


class C2AuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.signals = [{
            "slug": "muscle-fatness", "title": "Muscle & Fatness",
            "vial": 6, "order": 8,
            "body": "LITTLE BILLIE LOST ITS WILLIE!\n\nMiddle finger…\nDead.",
            "status": "archived"
        }]
        self.payload = {
            "schema_version": 1, "total": 1,
            "signals": [{
                "title": "Muscle & Fatness", "vial": 6, "order": 8,
                "url": "/AIphaD0ctrine/signals/muscle-fatness/",
                "lyrics_status": "archived",
                "lyrics": "LITTLE BILLIE LOST ITS WILLIE!\nMiddle finger…\nDead."
            }]
        }

    def test_valid_index_from_canonical_lyrics(self) -> None:
        self.assertEqual(audit_index(self.payload, self.signals), [])

    def test_index_detects_missing_final_line(self) -> None:
        self.payload["signals"][0]["lyrics"] = "LITTLE BILLIE LOST ITS WILLIE!"
        self.assertTrue(any("final lyric" in e for e in audit_index(self.payload, self.signals)))

    def test_index_detects_untrusted_offsite_destination(self) -> None:
        self.payload["signals"][0]["url"] = "https://stranger.invalid/redirect"
        self.assertTrue(any("invalid or external URL" in e for e in
                            audit_index(self.payload, self.signals)))

    def test_index_rejects_duplicate_destination(self) -> None:
        self.payload["signals"].append(dict(self.payload["signals"][0]))
        self.payload["total"] = 2
        self.assertTrue(any("duplicate song URL" in e for e in
                            audit_index(self.payload, self.signals)))

    def test_signal_metadata_with_cover_and_canonical(self) -> None:
        problems, warnings = audit_head(head(), SONG_URL, require_art=True)
        self.assertEqual(problems, [])
        self.assertEqual(warnings, [])

    def test_noindex_is_not_allowed_on_signal_page(self) -> None:
        problems, _ = audit_head(head(noindex=True), SONG_URL)
        self.assertTrue(any("noindex" in e for e in problems))

    def test_search_interface_must_be_noindex(self) -> None:
        problems, _ = audit_head(head(noindex=True), SONG_URL,
                                 indexable=False)
        self.assertEqual(problems, [])
        problems, _ = audit_head(head(), SONG_URL, indexable=False)
        self.assertTrue(any("noindex" in e for e in problems))

    def test_wrong_canonical_and_missing_description_fail(self) -> None:
        problems, _ = audit_head(head(ROOT_URL, description=False), SONG_URL)
        self.assertTrue(any("Canonical" in e for e in problems))
        self.assertTrue(any("description" in e for e in problems))

    def test_missing_og_cover_is_detected(self) -> None:
        problems, _ = audit_head(head(cover=False), SONG_URL, require_art=True)
        self.assertTrue(any("cover" in e for e in problems))


    def test_jekyll_heading_duplicate_id_blocks_search(self) -> None:
        markup = (
            '<h1 id="signal-search">Signal search</h1>'
            '<section id="signal-search" data-index-url="/AIphaD0ctrine/assets/search-index.json">'
            '<form id="signal-search-form"></form>'
            '<input id="signal-query"><select id="signal-vial"></select>'
            '<div id="signal-results"></div><p id="signal-search-status"></p></section>'
        )
        self.assertTrue(audit_search_application(markup))

    def test_unique_search_shell_accepts_heading_slug(self) -> None:
        markup = (
            '<h1 id="signal-search">Signal search</h1>'
            '<section id="signal-search-app" data-index-url="/AIphaD0ctrine/assets/search-index.json">'
            '<form id="signal-search-form"></form>'
            '<input id="signal-query"><select id="signal-vial"></select>'
            '<div id="signal-results"></div><p id="signal-search-status"></p></section>'
        )
        self.assertEqual(audit_search_application(markup), [])

    def test_duplicated_real_search_app_id_fails(self) -> None:
        markup = (
            '<h1 id="signal-search-app">Signal search</h1>'
            '<section id="signal-search-app" data-index-url="/AIphaD0ctrine/assets/search-index.json">'
            '<form id="signal-search-form"></form>'
            '<input id="signal-query"><select id="signal-vial"></select>'
            '<div id="signal-results"></div><p id="signal-search-status"></p></section>'
        )
        self.assertTrue(any("Duplicate" in message for message in audit_search_application(markup)))



if __name__ == "__main__":
    unittest.main()
