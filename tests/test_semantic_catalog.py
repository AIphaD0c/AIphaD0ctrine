"""Offline G3 tests: version identity, truthful grouping and rendered catalogue."""
import copy
import html
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from validate_catalog import source_catalog
from validate_semantic_catalog import (
    HOME, PETA, expected_recording, expected_vial, expected_peta,
    read_transmission, transmission_errors, rendered_semantic_errors,
)


class SemanticCatalogTests(unittest.TestCase):
    def setUp(self):
        self.vials, self.signals, errors = source_catalog(ROOT)
        self.assertEqual(errors, [])
        self.tracks = read_transmission(ROOT)

    def test_peta_preserves_canonical_sequence(self):
        self.assertEqual(transmission_errors(self.tracks, self.signals), [])
        self.assertEqual([(t["title"], t["original_slug"]) for t in self.tracks], [
            ("t<0", None), ("t=0", "t-0"), ("Sugar Cane", "sugar-cane"),
            ("Heat Without Heirs", "heat-without-heirs"), ("T → 0", "t-to-0"),
            ("Vestigial Mind", "vestigial-mind"), ("CxC", "cxc"),
            ("Waisted Time", "wasted-time"),
            ("End Trophy", "end-trophy-optimized-obligated"),
        ])

    def test_distinct_recordings_shared_works(self):
        originals = {s["slug"]: expected_recording(s) for s in self.signals}
        album = expected_peta(self.tracks)
        recordings = [x["item"] for x in album["track"]["itemListElement"]]
        ids = {x["@id"] for x in originals.values()}
        self.assertEqual(len(ids), len(originals))
        for t, version in zip(self.tracks, recordings):
            self.assertNotIn(version["@id"], ids)
            ids.add(version["@id"])
            if t["original_slug"]:
                self.assertEqual(version["recordingOf"]["@id"],
                                 originals[t["original_slug"]]["recordingOf"]["@id"])
            else:
                self.assertEqual(version["recordingOf"]["@id"], PETA + "#work-t-before-zero")
        self.assertEqual(len(ids), len(self.signals) + len(self.tracks))
        self.assertNotIn("isrcCode", album)
        self.assertNotIn("datePublished", album)

    def test_vials_are_playlists_not_inferred_albums(self):
        for vial in self.vials:
            number = vial["number"]
            group = expected_vial(number, self.signals)
            self.assertEqual(group["@type"], "MusicPlaylist")
            members = [x["item"]["@id"] for x in group["track"]["itemListElement"]]
            self.assertEqual(len(members), group["numTracks"])
            for song in self.signals:
                if song["vial"] == number:
                    record = expected_recording(song)
                    self.assertIn(record["@id"], members)
                    self.assertEqual(record["inPlaylist"]["@id"], group["@id"])
                    self.assertNotIn("inAlbum", record)

    def test_invalid_mapping_fails_closed(self):
        for field, value in (("original_slug", "missing"), ("key", "t-before-zero"),
                             ("title", ""), ("original_slug", None)):
            rows = copy.deepcopy(self.tracks)
            rows[1][field] = value
            self.assertTrue(transmission_errors(rows, self.signals))
        self.assertTrue(transmission_errors(self.tracks[1:], self.signals))

    def test_rendered_graph_and_visible_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            built = Path(tmp)
            def write(path, obj, body=""):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('<script type="application/ld+json">' + json.dumps(obj)
                                + '</script>' + body, encoding="utf-8")
            for song in self.signals:
                write(built / "signals" / song["slug"] / "index.html",
                      dict(expected_recording(song), image=HOME + "assets/images/cover.png"))
            for vial in self.vials:
                number = vial["number"]
                write(built / f"vial{number}.html",
                      dict(expected_vial(number, self.signals), image=HOME + "assets/images/cover.png"))
            peta = built / "peta-fab/index.html"
            body = '<ol class="transmission-tracks">'
            for row in self.tracks:
                title = html.escape(row["title"])
                slug = row["original_slug"]
                body += (f'<li><a href="/AIphaD0ctrine/signals/{slug}/">{title}</a></li>'
                         if slug else f"<li>{title} · instrumental</li>")
            body += "</ol>"
            album = expected_peta(self.tracks)
            write(peta, album, body)
            self.assertEqual(rendered_semantic_errors(built, self.vials, self.signals, self.tracks), [])
            write(peta, album, body.replace("Waisted Time", "Wasted Time"))
            self.assertTrue(rendered_semantic_errors(built, self.vials, self.signals, self.tracks))
            album["track"]["itemListElement"][1]["item"]["@id"] = HOME + "signals/t-0/#recording"
            write(peta, album, body)
            self.assertTrue(rendered_semantic_errors(built, self.vials, self.signals, self.tracks))


if __name__ == "__main__":
    unittest.main()
