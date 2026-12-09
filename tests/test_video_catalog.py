"""G4 offline tests: no time-only release, truthful identity and sitemap."""
import copy
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from validate_video_catalog import (  # noqa: E402
    HOME, WATCH, PLAYER, collect_records, record_errors, expected_video, rendered_errors,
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


if __name__ == "__main__":
    unittest.main()
