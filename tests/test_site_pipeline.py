"""Smoke tests for deterministic site image and sitemap handling."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from optimize_site_images import add_webp_fallbacks, optimize_assets  # noqa: E402
from validate_site import SITEMAP_NS, validate_site  # noqa: E402


class SitePipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "assets/images").mkdir(parents=True)
        (self.root / "index.html").write_text(
            '<img src="/AIphaD0ctrine/assets/images/Test.PNG" alt="Test">', encoding="utf-8"
        )
        image = Image.effect_noise((640, 640), 100).convert("RGB")
        image.save(self.root / "assets/images/Test.PNG")

    def write_sitemap(self, namespace: str = SITEMAP_NS) -> None:
        (self.root / "sitemap.xml").write_text(
            f'<?xml version="1.0"?><urlset xmlns="{namespace}">'
            '<url><loc>https://aiphad0c.github.io/AIphaD0ctrine/</loc></url></urlset>',
            encoding="utf-8",
        )

    def test_webp_keeps_source_image_and_adds_fallback(self) -> None:
        counts = optimize_assets(self.root)
        self.assertEqual(counts["optimized"], 1)
        updated = add_webp_fallbacks(self.root, "/AIphaD0ctrine")
        self.assertEqual(updated, 1)
        self.assertTrue((self.root / "assets/images/Test.PNG").is_file())
        self.assertTrue((self.root / "assets/images/Test.webp").is_file())
        html = (self.root / "index.html").read_text(encoding="utf-8")
        self.assertIn("<picture>", html)
        self.assertIn('srcset="/AIphaD0ctrine/assets/images/Test.webp"', html)
        self.assertIn('src="/AIphaD0ctrine/assets/images/Test.PNG"', html)

    def test_site_checks_sitemap_namespace(self) -> None:
        self.write_sitemap()
        self.assertEqual(validate_site(self.root, required_pages=("index.html",)), [])
        self.write_sitemap("https://www.sitemaps.org/schemas/sitemap/0.9")
        self.assertTrue(any("namespace" in x for x in validate_site(self.root, required_pages=("index.html",))))

    def test_missing_image_rejected(self) -> None:
        self.write_sitemap()
        (self.root / "assets/images/Test.PNG").unlink()
        self.assertTrue(any("Missing image" in x for x in validate_site(self.root, required_pages=("index.html",))))

    def test_no_aiphad0m_published(self) -> None:
        self.write_sitemap()
        (self.root / "AIphaD0m").mkdir()
        self.assertTrue(any("AIphaD0m" in x for x in validate_site(self.root, required_pages=("index.html",))))


if __name__ == "__main__":
    unittest.main()
