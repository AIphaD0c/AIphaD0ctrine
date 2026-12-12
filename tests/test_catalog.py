"""Catalog invariants: one source per signal, no fabricated lyrics or URLs."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from validate_catalog import source_catalog, built_catalog  # noqa: E402


class CatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for folder in ("_signals", "_data", "assets/images"):
            (self.root / folder).mkdir(parents=True)
        (self.root / "assets/images/vial1.PNG").write_bytes(b"fake cover")
        (self.root / "vial1.md").write_text("---\nlayout: vial\nvial: 1\n---\n", encoding="utf-8")
        (self.root / "_data/vials.yml").write_text(
            '- number: 1\n  cover: "/assets/images/vial1.PNG"\n'
            '  soundcloud_url: "https://soundcloud.com/aiphad0c/sets/first"\n',
            encoding="utf-8",
        )
        self.write_signal("first", 1, "The pattern stayed.")

    def write_signal(
        self, name: str, order: int, lyrics: str,
        *, status: str = "archived", extra: str = ""
    ) -> None:
        (self.root / "_signals" / f"{name}.md").write_text(
            "---\n" + f"title: {json.dumps(name)}\nvial: 1\norder: {order}\n"
            f"layout: signal\nlyrics_status: {status}\n{extra}---\n\n{lyrics}\n",
            encoding="utf-8",
        )

    def test_valid_catalog(self) -> None:
        vials, signals, problems = source_catalog(self.root)
        self.assertEqual(problems, [])
        self.assertEqual(len(signals), 1)
        self.assertEqual(vials[0]["number"], 1)

    def test_duplicate_order_is_rejected(self) -> None:
        self.write_signal("second", 1, "Another signal.")
        *_, problems = source_catalog(self.root)
        self.assertTrue(any("duplicate track order" in p for p in problems))

    def test_empty_lyrics_must_be_declared(self) -> None:
        self.write_signal("first", 1, "")
        *_, problems = source_catalog(self.root)
        self.assertTrue(any("lyrics_status" in p for p in problems))
        self.write_signal("first", 1, "", status="not_archived")
        *_, problems = source_catalog(self.root)
        self.assertEqual(problems, [])

    def test_instrumental_has_no_lyric_body(self) -> None:
        self.write_signal("first", 1, "", status="instrumental")
        *_, problems = source_catalog(self.root)
        self.assertEqual(problems, [])
        self.write_signal("first", 1, "Invented words", status="instrumental")
        *_, problems = source_catalog(self.root)
        self.assertTrue(any("lyrics_status" in p for p in problems))

    def test_unverified_insecure_music_links_rejected(self) -> None:
        self.write_signal("first", 1, "The pattern stayed.",
                          extra='spotify_url: "http://example.invalid/track"\n')
        *_, problems = source_catalog(self.root)
        self.assertIn("first.md/spotify_url: URL must be HTTPS on open.spotify.com", problems)

    def test_missing_compiled_page_fails(self) -> None:
        vials, signals, problems = source_catalog(self.root)
        self.assertFalse(problems)
        built = self.root / "_site"
        built.mkdir()
        errors = built_catalog(built, vials, signals)
        self.assertTrue(any("Missing individual signal page" in p for p in errors))


if __name__ == "__main__":
    unittest.main()
