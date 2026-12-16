"""G4 offline tests: no time-only release, truthful identity and sitemap."""
import json
import sys
import xml.etree.ElementTree as ET
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from validate_video_catalog import (  # noqa: E402
    HOME, WATCH, PLAYER, collect_records, record_errors, expected_video, rendered_errors,
    source_candidates, read_front,
)

NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)
ID = "abcdefghijk"


def example():
    candidate = {"video_id": ID, "parent_url": "/signals/fixture/",
                 "about_id": HOME + "signals/fixture/#recording",
                 "scheduled_at": "2026-12-18T10:00:00Z"}
    record = {"layout": "watch", "title": "Fixture", "description": "Fixture video",
              "video_id": ID, "source_path": "_signals/fixture.md",
              "parent_url": candidate["parent_url"], "about_id": candidate["about_id"],
              "thumbnail_url": "https://i.ytimg.com/vi/" + ID + "/hqdefault.jpg",
              "upload_date": "2026-12-18T10:00:00Z",
              "public_verified_at": "2026-12-18T10:01:00Z", "visibility": "public",
              "embed_verified": True, "thumbnail_verified": True,
              "evidence_type": "carbon_public_playback_verified", "evidence_url": WATCH + ID}
    return candidate, record


class VideoCatalogTests(unittest.TestCase):
    def test_public_evidence_and_time_boundary(self):
        c, r = example()
        self.assertEqual(record_errors(r, c, NOW), [])
        self.assertTrue(record_errors(r, c, datetime(2026, 12, 18, 9, 59, tzinfo=timezone.utc)))
        self.assertTrue(record_errors(r, c, datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)))
        self.assertEqual(record_errors(r, c, datetime(2026, 12, 18, 10, 1, tzinfo=timezone.utc)), [])

    def test_time_alone_never_authorizes_publication(self):
        c, r = example()
        for field, value in (("visibility", "unlisted"), ("visibility", "private"),
                             ("evidence_type", "scheduled"), ("public_verified_at", None),
                             ("upload_date", "2026-12-17T10:00:00Z")):
            item = dict(r, **{field: value})
            self.assertTrue(record_errors(item, c, NOW))
        del r["public_verified_at"]
        self.assertTrue(record_errors(r, c, NOW))

    def test_identity_and_metadata_rejected_if_wrong(self):
        c, r = example()
        for field, value in (("video_id", "differentID"), ("about_id", HOME + "#artist"),
                             ("thumbnail_url", "https://example.invalid/a.jpg"),
                             ("evidence_url", "https://youtu.be/abcdefghijk"),
                             ("embed_verified", False), ("thumbnail_verified", False),
                             ("description", "<script>"), ("duration", "PT0S")):
            self.assertTrue(record_errors(dict(r, **{field: value}), c, NOW))
        self.assertTrue(record_errors(r, None, NOW))

    def test_videoobject_keeps_unknown_duration_out(self):
        _, r = example()
        obj = expected_video("fixture", r)
        self.assertEqual(obj["@id"], HOME + "videos/fixture/#video")
        self.assertEqual(obj["embedUrl"], PLAYER + ID)
        self.assertEqual(obj["about"]["@id"], r["about_id"])
        self.assertNotIn("duration", obj)
        r["duration"] = "PT3M14S"
        self.assertEqual(expected_video("fixture", r)["duration"], "PT3M14S")

    def test_current_source_and_scheduled_exclusion(self):
        records, candidates, errors = collect_records(ROOT, datetime.now(timezone.utc))
        self.assertEqual(errors, [])
        self.assertGreaterEqual(len(candidates), 10)
        # A reviewed record, never the mere presence of a schedule, is required.
        self.assertTrue({m["video_id"] for m in records.values()} <=
                        {m["video_id"] for m in candidates.values()})

    def test_peta_live_links_bind_to_existing_album_recordings(self):
        records, candidates, errors = collect_records(ROOT, datetime.now(timezone.utc))
        self.assertEqual(errors, [])
        live = {k: v for k, v in candidates.items() if k.endswith(":live")}
        self.assertEqual(len(live), 9)
        self.assertEqual(len({m["short_id"] for m in live.values()}), 9)
        for key, candidate in live.items():
            slug = "peta-fab-live-" + key.split("#recording-")[1].removesuffix(":live")
            self.assertEqual(records[slug]["about_id"], candidate["about_id"])
            self.assertEqual(records[slug]["video_id"], candidate["video_id"])
            self.assertNotEqual(candidate["video_id"], candidate["short_id"])

    def test_peta_live_table_and_id_map_reject_mismatch(self):
        source = (ROOT / "peta-fab.md").read_text(encoding="utf-8")
        self.assertIn("| Track | Concert video | YouTube Short | Instagram Reel |", source)
        self.assertNotIn("| Watch here |", source)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            page = root / "peta-fab.md"
            page.write_text(source, encoding="utf-8")
            self.assertEqual(len([k for k in source_candidates(root) if k.endswith(":live")]), 9)
            live_ids = read_front(page)["live_video_ids"]
            id_line = '  "t-0": "' + live_ids["t-0"] + '"'
            duplicate = '  "t-0": "' + live_ids["t-before-zero"] + '"'
            # Missing canonical ID, invalid ID, duplicate ID and mismatched watch-page key.
            for broken in (
                source.replace(id_line + "\n", ""),
                source.replace(id_line, '  "t-0": "invalid"'),
                source.replace(id_line, duplicate),
                source.replace("/videos/peta-fab-live-t-0/", "/videos/peta-fab-live-t-before-zero/"),
            ):
                self.assertNotEqual(broken, source)
                page.write_text(broken, encoding="utf-8")
                with self.assertRaises(ValueError):
                    source_candidates(root)

    def test_empty_sitemap_and_embargo_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            built = Path(tmp)
            (built / "video-sitemap.xml").write_text(
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>')
            (built / "sitemap.xml").write_text(
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>')
            (built / "robots.txt").write_text("User-agent: *\n")
            candidate, _ = example()
            candidates = {"fixture": candidate}
            self.assertEqual(rendered_errors(built, {}, candidates), [])
            (built / "index.html").write_text("<!-- " + ID + " -->")
            self.assertTrue(rendered_errors(built, {}, candidates))


    def test_populated_watch_page_and_sitemap(self):
        candidate, record = example()
        with tempfile.TemporaryDirectory() as tmp:
            built = Path(tmp)
            page = built / "videos/fixture/index.html"
            parent = built / "signals/fixture/index.html"
            page.parent.mkdir(parents=True)
            parent.parent.mkdir(parents=True)
            obj = expected_video("fixture", record)
            url = obj["url"]
            page.write_text(
                '<link rel="canonical" href="' + url + '">'
                '<script type="application/ld+json">' + json.dumps(obj) + '</script>'
                '<iframe src="' + PLAYER + ID + '"></iframe>'
                '<a href="' + WATCH + ID + '">YouTube</a>'
                '<a href="/AIphaD0ctrine/signals/fixture/">Back</a>', encoding="utf-8")
            parent.write_text('<a href="/AIphaD0ctrine/videos/fixture/">Watch</a>',
                              encoding="utf-8")
            ns = "http://www.sitemaps.org/schemas/sitemap/0.9"
            vn = "http://www.google.com/schemas/sitemap-video/1.1"
            main = ET.Element("{" + ns + "}urlset")
            row = ET.SubElement(main, "{" + ns + "}url")
            ET.SubElement(row, "{" + ns + "}loc").text = url
            ET.ElementTree(main).write(built / "sitemap.xml", encoding="utf-8")
            vid = ET.SubElement(row, "{" + vn + "}video")
            for key, value in {
                "thumbnail_loc": record["thumbnail_url"], "title": record["title"],
                "description": record["description"], "player_loc": PLAYER + ID,
                "publication_date": record["upload_date"],
            }.items():
                ET.SubElement(vid, "{" + vn + "}" + key).text = value
            ET.ElementTree(main).write(built / "video-sitemap.xml", encoding="utf-8")
            (built / "robots.txt").write_text("Sitemap: " + HOME + "video-sitemap.xml\n")
            records = {"fixture": record}
            candidates = {"fixture": candidate}
            self.assertEqual(rendered_errors(built, records, candidates), [])
            parent.write_text("Backlink missing", encoding="utf-8")
            self.assertTrue(rendered_errors(built, records, candidates))


if __name__ == "__main__":
    unittest.main()
