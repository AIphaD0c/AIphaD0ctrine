"""G5 graph and crawl policy regressions; no network."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from audit_machine_readability import (
    HOME, ARTIST_ID, audit_graph, audit_navigation, audit_crawl_policy, local_destination,
    verification_sitemap_urls,
)


class MachineReadabilityTests(unittest.TestCase):
    def test_graph_references_are_not_duplicate_definitions(self):
        record = HOME + "signals/one/#recording"
        docs = {HOME: {"@id": ARTIST_ID, "@type": "MusicGroup"},
                HOME + "signals/one/": {
                    "@id": record, "@type": "MusicRecording",
                    "byArtist": {"@id": ARTIST_ID, "@type": "MusicGroup"}}}
        expected = {ARTIST_ID: "MusicGroup", record: "MusicRecording"}
        errors, metrics = audit_graph(docs, expected)
        self.assertEqual(errors, [])
        self.assertEqual(metrics["entity_ids_defined_once"], 2)
        self.assertEqual(metrics["entity_reference_occurrences"], 1)
        docs[HOME]["duplicate"] = {"@id": ARTIST_ID, "@type": "MusicGroup"}
        self.assertTrue(audit_graph(docs, expected)[0])

    def test_unknown_missing_conflicting_entities(self):
        docs = {HOME: {"@id": ARTIST_ID, "@type": "MusicRecording",
                      "about": {"@id": HOME + "#unknown"}}}
        errors, _ = audit_graph(docs, {ARTIST_ID: "MusicGroup"})
        self.assertTrue(any("unknown" in x for x in errors))
        self.assertTrue(any("inconsistent" in x for x in errors))
        self.assertTrue(any("found 0" in x for x in errors))

    def test_internal_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.html").write_text("home")
            self.assertEqual(local_destination(root, HOME, "/AIphaD0ctrine/")[0], HOME)
            self.assertIsNone(local_destination(root, HOME, "https://example.invalid/a"))
            for link in ("/other/", "/AIphaD0ctrine/missing/",
                         "/AIphaD0ctrine/%2e%2e/a", "javascript:alert(1)"):
                with self.subTest(link=link), self.assertRaises(ValueError):
                    local_destination(root, HOME, link)

    def test_static_reachability_and_duplicate_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b = root / "index.html", root / "other/index.html"
            b.parent.mkdir()
            other = HOME + "other/"
            def page(url, content):
                return '<link rel="canonical" href="' + url + '">' + \
                       '<meta property="og:url" content="' + url + '">' + content
            a.write_text(page(HOME, '<a href="/AIphaD0ctrine/other/">Other</a>'))
            b.write_text(page(other, '<p id="one">Other</p>'))
            pages = {HOME: a, other: b}
            errors, _, metrics = audit_navigation(root, pages, set(pages), set())
            self.assertEqual(errors, [])
            self.assertEqual(metrics["indexable_pages_reachable"], 2)
            a.write_text(page(HOME, "no link"))
            b.write_text(page(other, '<p id="one"></p><p id="one"></p>'))
            errors, _, _ = audit_navigation(root, pages, set(pages), set())
            self.assertTrue(any("not reachable" in x for x in errors))
            self.assertTrue(any("duplicate HTML ID" in x for x in errors))

    def test_reviewed_robots_and_exact_sitemap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            robot = root / "robots.txt"
            site = root / "sitemap.xml"
            robot.write_text("User-agent: *\nAllow: /\nSitemap: " + HOME + "sitemap.xml\n")
            site.write_text('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                            '<url><loc>' + HOME + '</loc></url></urlset>')
            self.assertEqual(audit_crawl_policy(root, {HOME}, False), [])
            robot.write_text(robot.read_text() + "User-agent: Googlebot\nDisallow: /\n")
            self.assertTrue(audit_crawl_policy(root, {HOME}, False))
            robot.write_text("User-agent: *\nAllow: /\nSitemap: " + HOME + "sitemap.xml\n")
            self.assertTrue(audit_crawl_policy(root, {HOME, HOME + "missing/"}, False))
            self.assertTrue(audit_crawl_policy(root, {HOME}, True))


    def test_static_verification_is_not_content_or_arbitrary_extra_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source"
            built = Path(tmp) / "built"
            source.mkdir()
            built.mkdir()
            name = "google0123456789abcdef.html"
            content = "google-site-verification: " + name
            (source / name).write_text(content)
            (built / name).write_text(content)
            (built / "robots.txt").write_text(
                "User-agent: *\nAllow: /\nSitemap: " + HOME + "sitemap.xml\n")
            sitemap = built / "sitemap.xml"
            sitemap.write_text('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                               '<url><loc>' + HOME + '</loc></url><url><loc>'
                               + HOME + name + '</loc></url></urlset>')
            technical = verification_sitemap_urls(source, built)
            self.assertEqual(technical, {HOME + name})
            self.assertEqual(audit_crawl_policy(built, {HOME}, False, technical), [])
            self.assertTrue(audit_crawl_policy(built, {HOME}, False))
            (built / name).write_text("different content")
            self.assertEqual(verification_sitemap_urls(source, built), set())


if __name__ == "__main__":
    unittest.main()
