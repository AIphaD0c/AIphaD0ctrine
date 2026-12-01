#!/usr/bin/env python3
"""Fail deployment when the compiled Jekyll site has broken core assets."""

from __future__ import annotations

import argparse
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote

from optimize_site_images import local_image_path

BASE_URL = "https://aiphad0c.github.io/AIphaD0ctrine/"
SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
REQUIRED_PAGES = (
    "index.html", "about/index.html", "lyrics/index.html",
    *(f"vial{i}.html" for i in range(1, 7)),
)
IMG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE | re.DOTALL)
SRC_RE = re.compile(r"\bsrc\s*=\s*([\"'])(.*?)\1", re.IGNORECASE | re.DOTALL)
SOURCE_RE = re.compile(r"<source\b[^>]*>", re.IGNORECASE | re.DOTALL)
SRCSET_RE = re.compile(r"\bsrcset\s*=\s*([\"'])(.*?)\1", re.IGNORECASE | re.DOTALL)


def validate_site(root: Path, required_pages: tuple[str, ...] = REQUIRED_PAGES) -> list[str]:
    problems: list[str] = []
    for file in required_pages:
        if not (root / file).is_file():
            problems.append(f"Missing required page: {file}")
    if (root / "AIphaD0m").exists():
        problems.append("AIphaD0m code should not be published inside the public website")
    if (root / "scripts").exists():
        problems.append("Build scripts should not be included in the public website")

    sitemap_path = root / "sitemap.xml"
    if not sitemap_path.is_file():
        problems.append("Missing sitemap.xml (jekyll-sitemap must generate it)")
    else:
        try:
            doc = ET.parse(sitemap_path)
            if doc.getroot().tag != f"{{{SITEMAP_NS}}}urlset":
                problems.append("Sitemap namespace must be the sitemaps.org HTTP namespace")
            seen = set()
            for loc in doc.findall(f".//{{{SITEMAP_NS}}}loc"):
                url = (loc.text or "").strip()
                if not url.startswith(BASE_URL):
                    problems.append(f"Unexpected sitemap URL: {url}")
                    continue
                if url in seen:
                    problems.append(f"Duplicate sitemap URL: {url}")
                seen.add(url)
                slug = unquote(url[len(BASE_URL):].split("?", 1)[0].split("#", 1)[0])
                target = (root / slug / "index.html") if not slug or slug.endswith("/") else (root / slug)
                if not target.is_file():
                    problems.append(f"Sitemap points to missing output: {url}")
            if not seen:
                problems.append("Sitemap has no URLs")
        except ET.ParseError as exc:
            problems.append(f"Malformed sitemap.xml: {exc}")

    for page in root.rglob("*.html"):
        content = page.read_text(encoding="utf-8")
        for tag in IMG_RE.findall(content):
            src = SRC_RE.search(tag)
            if not src:
                continue
            local = local_image_path(root, page, src.group(2), "/AIphaD0ctrine")
            if local is not None and not local.is_file():
                problems.append(f"Missing image in {page.relative_to(root)}: {src.group(2)}")
        for tag in SOURCE_RE.findall(content):
            srcset = SRCSET_RE.search(tag)
            if not srcset:
                continue
            for entry in srcset.group(2).split(","):
                uri = entry.strip().split()[0] if entry.strip() else ""
                if not uri:
                    continue
                local = local_image_path(root, page, uri, "/AIphaD0ctrine")
                if local is not None and not local.is_file():
                    problems.append(f"Missing source image in {page.relative_to(root)}: {uri}")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("_site"))
    args = parser.parse_args()
    problems = validate_site(args.root)
    if problems:
        for msg in problems:
            print(f"ERROR: {msg}")
        raise SystemExit(1)
    print(f"PASS: core pages, sitemap and local images validated under {args.root}")


if __name__ == "__main__":
    main()
