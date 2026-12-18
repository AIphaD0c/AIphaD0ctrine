"""J7 offline contract tests for the root and the two public sitemap bodies."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from origin_validation import ERROR_CODES, HOME, SITEMAP, VIDEO_NS, validate

WATCH = HOME + "videos/watch/"
GOOGLE = "google0123456789abcdef.html"
ROBOTS = (f"# Root\r\nSitemap: {HOME}video-sitemap.xml # films\r\n"
          f"  sitemap:  {HOME}sitemap.xml\r\n").encode()
ROW = """<v:video>
<v:thumbnail_loc>https://i.ytimg.com/vi/abcdefghijk/maxresdefault.jpg</v:thumbnail_loc>
<v:title>One &amp; two</v:title><v:description>A film</v:description>
<v:player_loc>https://www.youtube-nocookie.com/embed/abcdefghijk</v:player_loc>
<v:publication_date>2026-01-01T00:00:00Z</v:publication_date>
</v:video>"""


def xml(urls, extra=""):
    entries = "".join(f"<url><loc>{url}</loc>{extra}</url>" for url in urls)
    return f'<urlset xmlns="{SITEMAP}" xmlns:v="{VIDEO_NS}">{entries}</urlset>'.encode()


class OriginValidationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "_signals").mkdir()
        (self.root / "_signals/test.md").touch()
        (self.root / "vial7.md").touch()
        (self.root / "vial1_static.md").touch()
        (self.root / GOOGLE).write_text("google-site-verification: " + GOOGLE)
        (self.root / "_videos").mkdir()
        (self.root / "_videos/watch.md").write_text("""---
video_id: abcdefghijk
thumbnail_url: https://i.ytimg.com/vi/abcdefghijk/maxresdefault.jpg
title: "One & two"
description: A film
upload_date: "2026-01-01T00:00:00Z"
---
""")
        self.pages = [HOME + path for path in
                      ("", "about/", "lyrics/", "peta-fab/", "vial7.html", "signals/test/")]
        self.pages.append(WATCH)

    def errors(self, **docs):
        errors = validate(self.root, docs)[1]
        self.assertEqual(errors, sorted(set(errors)))
        for error in errors:
            self.assertRegex(error, r"^(robots|main|video):[a-z_]+(:[0-9a-f]{12})?$")
            self.assertIn(":".join(error.split(":")[:2]), ERROR_CODES)
        return errors

    def test_exact_sets_optional_verification_and_missing_transports(self):
        docs = {"robots": ROBOTS, "main": xml(self.pages + [HOME + GOOGLE]),
                "video": xml([WATCH], ROW)}
        self.assertEqual(validate(self.root, docs), ({"main": 8, "video": 1}, []))
        self.assertEqual(validate(self.root, {"main": xml(self.pages)}), ({"main": 7}, []))
        self.assertEqual(self.errors(video=docs["video"]), [])
        self.assertEqual(validate(self.root, {}), ({}, []))

    def test_robot_exact_pair(self):
        for body in (b"", ROBOTS.splitlines()[1], ROBOTS * 2,
                     ROBOTS.replace(b"AIphaD0ctrine", b"aiphad0ctrine"),
                     ROBOTS + b"User-agent: *\nDisallow: /", b"\xff"):
            self.assertTrue(self.errors(robots=body))

    def test_malformed_structure_and_unsafe_xml(self):
        for body in (b"\xff", b"<urlset>", xml([]), xml([HOME]).replace(b"/0.9", b"/1.1"),
                     xml([""]), xml([HOME], "<loc>extra</loc>"),
                     xml([HOME]).replace(b"<url>", b"<wrong>").replace(b"</url>", b"</wrong>"),
                     b'<!DOCTYPE urlset [<!ENTITY x "x">]>' + xml(self.pages),
                     xml(self.pages).decode().encode("utf-16")):
            with self.subTest(data=body[:20]):
                errors = self.errors(main=body, video=xml([WATCH], ROW))
                self.assertEqual(len(errors), 1)
                self.assertIn(errors[0], {"main:structure", "main:empty", "main:xml"})

    def test_stable_and_changed_signatures(self):
        extra = "https://foreign.invalid/secret"
        urls = self.pages[:-1] + [extra, extra]
        def check(entries):
            return self.errors(main=xml(entries), video=xml([WATCH], ROW))
        errors = check(urls)
        self.assertEqual([e.rsplit(":", 1)[0] for e in errors],
                         ["main:duplicate", "main:missing", "main:unexpected", "video:watch_pages"])
        self.assertEqual(errors, check(reversed(urls)))
        self.assertNotEqual(errors, check(self.pages[:-1] + [HOME + "search/"] * 2))
        self.assertTrue(self.errors(main=xml(self.pages + [HOME + "google0000000000000000.html"])))

    def test_video_metadata_and_catalogue_drift(self):
        for content in ("", ROW * 2, ROW.replace("embed/abcdefghijk", "embed/ABCDEFGHIJK"),
                        ROW.replace("v:title", "title"), ROW.replace("A film", "Other")):
            self.assertTrue(self.errors(video=xml([WATCH], content))[0].startswith("video:metadata:"))
        other = HOME + "videos/other/"
        errors = self.errors(main=xml(self.pages[:-1] + [other]), video=xml([other], ROW))
        self.assertEqual(len(errors), 4)  # Both agree with each other, both differ from source.
