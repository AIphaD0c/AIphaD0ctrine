#!/usr/bin/env python3
"""C2 deterministic audit: search-index integrity and public crawl readiness.

This checks the generated website, NOT Google's or Bing's actual index state.
No crawler credentials, visitor tracking or external requests are used.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

from validate_catalog import BASE_URL, source_catalog
from validate_artist_identity import validate_identity
from validate_platform_connectivity import validate_connectivity
from validate_semantic_catalog import read_transmission, transmission_errors, validate_semantics
from validate_video_catalog import collect_records, validate_videos
from audit_machine_readability import (
    expected_entities, audit_graph, audit_navigation, audit_crawl_policy,
    verification_sitemap_urls,
)
import yaml

PREFIX = "/AIphaD0ctrine/"
SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"


def compact(value: object) -> str:
    return re.sub(r"\s+", " ", html.unescape(str(value or ""))).strip()


def audit_index(payload: object, signals: list[dict]) -> list[str]:
    errors: list[str] = []
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        return ["Search index schema/version is incorrect"]
    records = payload.get("signals")
    if not isinstance(records, list):
        return ["Search index lacks a signals array"]
    if payload.get("total") != len(records):
        errors.append("Search index total does not match its signal count")
    indexed: dict[str, dict] = {}
    for entry in records:
        if not isinstance(entry, dict):
            errors.append("Search index entry is not an object")
            continue
        url = entry.get("url")
        if not isinstance(url, str) or not re.fullmatch(
                r"/AIphaD0ctrine/signals/[a-z0-9]+(?:-[a-z0-9]+)*/", url):
            errors.append("Search index has an invalid or external URL")
            continue
        if url in indexed:
            errors.append("Search index has a duplicate song URL: " + url)
        indexed[url] = entry
    for song in signals:
        url = PREFIX + "signals/" + song["slug"] + "/"
        row = indexed.get(url)
        if row is None:
            errors.append("Search index missing signal: " + song["slug"])
            continue
        for key in ("title", "vial", "order"):
            if row.get(key) != song[key]:
                errors.append(song["slug"] + ": indexed " + key + " mismatch")
        if row.get("lyrics_status") != song["status"]:
            errors.append(song["slug"] + ": lyrics status mismatch")
        lyrics = compact(row.get("lyrics", ""))
        if song["status"] == "archived":
            parts = [compact(v) for v in song["body"].splitlines() if v.strip()]
            if not lyrics or (parts and (parts[0] not in lyrics or parts[-1] not in lyrics)):
                errors.append(song["slug"] + ": index lost first or final lyric line")
        elif lyrics:
            errors.append(song["slug"] + ": missing lyrics were invented")
    if len(indexed) != len(signals):
        errors.append("Search index does not contain exactly one entry per signal")
    return errors


class HeadScanner(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.head = False
        self.title = False
        self.title_parts: list[str] = []
        self.metas: dict[str, list[str]] = {}
        self.links: dict[str, list[str]] = {}
        self.html_lang: str = ""

    def handle_starttag(self, tag: str, attributes: list[tuple[str, str | None]]) -> None:
        attrs = dict(attributes)
        if tag == "html":
            self.html_lang = attrs.get("lang") or ""
        if tag == "head":
            self.head = True
        if not self.head:
            return
        if tag == "title":
            self.title = True
        if tag == "meta":
            key = attrs.get("name") or attrs.get("property")
            if key:
                self.metas.setdefault(key.lower(), []).append(attrs.get("content") or "")
        if tag == "link":
            for rel in (attrs.get("rel") or "").lower().split():
                self.links.setdefault(rel, []).append(attrs.get("href") or "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.title = False
        elif tag == "head":
            self.head = False

    def handle_data(self, data: str) -> None:
        if self.head and self.title:
            self.title_parts.append(data)

    def value(self, key: str) -> str:
        items = self.metas.get(key, [])
        return items[0] if items else ""


class SearchAppScanner(HTMLParser):
    """Catch duplicate IDs and missing client-side search initialization markers."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.identifiers: Counter[str] = Counter()
        self.index_url: str | None = None

    def handle_starttag(self, tag: str, attributes: list[tuple[str, str | None]]) -> None:
        attrs = dict(attributes)
        identifier = attrs.get("id")
        if identifier:
            self.identifiers[identifier] += 1
        if tag == "section" and identifier == "signal-search-app":
            self.index_url = attrs.get("data-index-url")


def audit_search_application(markup: str) -> list[str]:
    parser = SearchAppScanner()
    parser.feed(markup)
    errors = [
        f"Duplicate HTML ID: {identifier}"
        for identifier, count in parser.identifiers.items() if count > 1
    ]
    if parser.identifiers["signal-search-app"] != 1:
        errors.append("Search application container must have exactly one unique ID")
    if parser.index_url != "/AIphaD0ctrine/assets/search-index.json":
        errors.append("Search application is not bound to the catalog index")
    for identifier in ("signal-search-form", "signal-query", "signal-vial",
                       "signal-results", "signal-search-status"):
        if parser.identifiers[identifier] != 1:
            errors.append(f"Search control missing or non-unique: {identifier}")
    return errors


def audit_head(markup: str, expected_canonical: str, *, indexable: bool = True,
               require_art: bool = False) -> tuple[list[str], list[str]]:
    parser = HeadScanner()
    parser.feed(markup)
    errors: list[str] = []
    warnings: list[str] = []
    title = compact("".join(parser.title_parts))
    description = compact(parser.value("description"))
    canonical = parser.links.get("canonical", [])
    robots = parser.value("robots").lower()
    if not title:
        errors.append("Missing HTML title")
    if not description:
        errors.append("Missing meta description")
    if not parser.html_lang:
        errors.append("Missing HTML language")
    if canonical != [expected_canonical]:
        errors.append("Canonical must appear exactly once and match the public URL")
    if indexable and "noindex" in robots:
        errors.append("Indexable archive page has noindex directive")
    if not indexable and "noindex" not in robots:
        errors.append("Search interface must be noindex")
    if compact(parser.value("og:title")) != title:
        errors.append("Open Graph title does not match HTML title")
    if not compact(parser.value("og:description")):
        errors.append("Missing Open Graph description")
    if require_art:
        art = parser.value("og:image")
        parsed = urlparse(art)
        if parsed.scheme != "https" or parsed.netloc != "aiphad0c.github.io" \
                or not parsed.path.startswith(PREFIX + "assets/images/"):
            errors.append("Missing or off-site Open Graph cover")
    if len(title) > 80:
        warnings.append("Title length over 80 characters (display may truncate)")
    if len(description) > 170:
        warnings.append("Description over 170 characters (display may truncate)")
    return errors, warnings


def audit(root: Path, source: Path) -> dict:
    vials, signals, catalog_errors = source_catalog(source)
    errors: list[str] = list(catalog_errors)
    warnings: list[str] = []
    count = Counter()
    expect = {
        "/": (root / "index.html", False),
        "/about/": (root / "about/index.html", False),
        "/lyrics/": (root / "lyrics/index.html", False),
        "/peta-fab/": (root / "peta-fab/index.html", False),
        "/annual-iterations/": (root / "annual-iterations/index.html", True),
        "/annual-iterations/merry-me-world/": (
            root / "annual-iterations/merry-me-world/index.html", False
        ),
    }
    for vial in vials:
        expect["/vial" + str(vial["number"]) + ".html"] = (
            root / ("vial" + str(vial["number"]) + ".html"), True
        )
    for signal in signals:
        expect["/signals/" + signal["slug"] + "/"] = (
            root / "signals" / signal["slug"] / "index.html", True
        )

    tracks, records = [], {}
    semantic_source_ok = not catalog_errors
    if semantic_source_ok:
        try:
            tracks = read_transmission(source)
            semantic_issues = transmission_errors(tracks, signals)
            records, _, video_issues = collect_records(source, datetime.now(timezone.utc))
            errors.extend(semantic_issues + video_issues)
            semantic_source_ok = not (semantic_issues or video_issues)
        except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as exc:
            errors.append("G5: source graph unavailable: " + str(exc))
            semantic_source_ok = False
    for slug in records:
        expect["/videos/" + slug + "/"] = (root / "videos" / slug / "index.html", False)

    for relative, (page, require_art) in expect.items():
        if not page.is_file():
            errors.append("Missing indexable page: " + relative)
            continue
        problems, notices = audit_head(page.read_text(encoding="utf-8"),
                                       BASE_URL.rstrip("/") + relative, require_art=require_art)
        count["audited_pages"] += 1
        if not problems:
            count["metadata_passes"] += 1
        errors.extend(relative + ": " + issue for issue in problems)
        warnings.extend(relative + ": " + note for note in notices)

    search_page = root / "search" / "index.html"
    if not search_page.is_file():
        errors.append("Interactive search page missing")
    else:
        content = search_page.read_text(encoding="utf-8")
        errors.extend("search/: " + issue for issue in audit_search_application(content))
        problems, notices = audit_head(content, BASE_URL + "search/",
                                       indexable=False)
        errors.extend("search/: " + issue for issue in problems)
        warnings.extend("search/: " + issue for issue in notices)
        for marker in ('id="signal-search-form"', '/assets/search-index.json',
                       '/assets/js/search-core.js', '/assets/js/search-ui.js'):
            if marker not in content:
                errors.append("Search page missing " + marker)

    index_path = root / "assets" / "search-index.json"
    if not index_path.is_file():
        errors.append("Compiled search index missing")
        index_bytes = 0
    else:
        index_bytes = index_path.stat().st_size
        try:
            errors.extend(audit_index(json.loads(index_path.read_text(encoding="utf-8")), signals))
        except json.JSONDecodeError as exc:
            errors.append("Search index is not valid JSON: " + str(exc))

    for asset in ("assets/js/search-core.js", "assets/js/search-ui.js"):
        if not (root / asset).is_file():
            errors.append("Missing client search asset: " + asset)

    sitemap = root / "sitemap.xml"
    sitemap_urls: set[str] = set()
    try:
        tree = ET.parse(sitemap)
        sitemap_urls = {
            (node.text or "").strip()
            for node in tree.findall(".//{" + SITEMAP_NS + "}loc")
        }
        for relative in expect:
            url = BASE_URL.rstrip("/") + relative
            if url not in sitemap_urls:
                errors.append("Crawl sitemap missing " + url)
        if BASE_URL + "search/" in sitemap_urls:
            errors.append("Noindex search interface must not be in sitemap")
        if BASE_URL + "assets/search-index.json" in sitemap_urls:
            errors.append("Machine-only index must not be in sitemap")
    except (OSError, ET.ParseError) as exc:
        errors.append("Unable to inspect sitemap: " + str(exc))

    robots = root / "robots.txt"
    if not robots.is_file():
        errors.append("robots.txt missing")
    else:
        text = robots.read_text(encoding="utf-8")
        if "Sitemap: " + BASE_URL + "sitemap.xml" not in text:
            errors.append("robots.txt does not advertise expected sitemap")

    # Reuse the domain-specific G1-G4 validators inside the existing C2 report.
    # Do not silently substitute source counts for rendered graph evidence.
    g5_status = "unavailable"
    if semantic_source_ok:
        before = len(errors)
        errors.extend(validate_identity(source, root, signals))
        errors.extend(validate_connectivity(source, root))
        errors.extend(validate_semantics(source, root, vials, signals))
        errors.extend(validate_videos(source, root))
        indexable = {BASE_URL.rstrip("/") + relative for relative in expect}
        pages = {BASE_URL.rstrip("/") + relative: path
                 for relative, (path, _) in expect.items()}
        pages[BASE_URL + "search/"] = search_page
        entities = expected_entities(vials, signals, tracks, records)
        graph_pages = {key.split("#", 1)[0] for key in entities}
        nav_errors, documents, nav_metrics = audit_navigation(
            root, pages, indexable, graph_pages)
        graph_errors, graph_metrics = audit_graph(documents, entities)
        errors.extend(nav_errors + graph_errors)
        technical = verification_sitemap_urls(source, root)
        errors.extend(audit_crawl_policy(root, indexable, bool(records), technical))
        count["technical_verification_sitemap_entries"] = len(sitemap_urls & technical)
        count.update(nav_metrics)
        count.update(graph_metrics)
        count["approved_watch_pages"] = len(records)
        g5_status = "pass" if len(errors) == before else "fail"

    count["indexable_expected"] = len(expect)
    count["signals"] = len(signals)
    count["vials"] = len(vials)
    count["sitemap_urls"] = len(sitemap_urls)

    return {
        "schema_version": 1,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": "pass" if not errors else "fail",
        "metrics": dict(count),
        "search_index_bytes": index_bytes,
        "g5": {
            "status": g5_status,
            "project_robots_policy": "reviewed allow-all; checked against generated file",
            "effective_origin_robots_policy": "not measured",
            "http_headers_and_live_crawler_access": "not measured",
            "external_indexation": "not measured",
        },
        "errors": errors,
        "warnings": warnings,
        "external_indexing": {
            "google": "not measured — requires authorized Search Console access",
            "bing": "not measured — requires authorized Webmaster Tools access",
            "search_query_statistics": "not collected",
        }
    }


def render_report(result: dict) -> str:
    n = result["metrics"]
    lines = [
        "# C2 — Catalog search and discoverability readiness",
        "",
        "**Build result:** " + result["status"].upper() + " · " + result["checked_at_utc"],
        "",
        "| Technical measure | Result |",
        "|---|---:|",
        "| Canonical songs | " + str(n.get("signals", 0)) + " |",
        "| VIALs | " + str(n.get("vials", 0)) + " |",
        "| Audited indexable pages | " + str(n.get("audited_pages", 0)) + " / "
            + str(n.get("indexable_expected", 0)) + " |",
        "| Metadata checks passed | " + str(n.get("metadata_passes", 0)) + " |",
        "| Sitemap URLs | " + str(n.get("sitemap_urls", 0)) + " |",
        "| Search index (bytes) | " + str(result["search_index_bytes"]) + " |",
        "| G5 graph audit | " + result.get("g5", {}).get("status", "unavailable") + " |",
        "| Canonical entity IDs defined once | " + str(n.get("entity_ids_defined_once", "unknown"))
            + " / " + str(n.get("entity_ids_expected", "unknown")) + " |",
        "| Static-reachable indexable pages | " + str(n.get("indexable_pages_reachable", "unknown")) + " |",
        "| Internal anchors checked | " + str(n.get("internal_anchors_checked", "unknown")) + " |",
        "| Approved watch pages | " + str(n.get("approved_watch_pages", "unknown")) + " |",
        "| Technical verification sitemap entries | "
            + str(n.get("technical_verification_sitemap_entries", "unknown")) + " |",
        "| Errors | " + str(len(result["errors"])) + " |",
        "| Warnings | " + str(len(result["warnings"])) + " |",
        "",
        "This is a **technical crawl-readiness check**, not evidence that "
        "Google or Bing has indexed the pages, ranked the site or referred visitors.",
        "Actual indexing and search performance require authorized Search Console "
        "or Bing Webmaster Tools data. Project robots.txt is not necessarily",
        "the effective origin-level robots policy; live HTTP access and headers",
        "are not measured by this offline build.",
        "",
    ]
    if result["errors"]:
        lines += ["## Blocking errors", ""]
        lines.extend("- " + e for e in result["errors"])
        lines.append("")
    if result["warnings"]:
        lines += ["## Non-blocking warnings", ""]
        lines.extend("- " + w for w in result["warnings"])
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("_site"))
    parser.add_argument("--source", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, default=Path("c2-report"))
    args = parser.parse_args()
    result = audit(args.root, args.source)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "discoverability.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    report = render_report(result)
    (args.output / "summary.md").write_text(report, encoding="utf-8")
    print(report)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(report + "\n")
    if result["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except OSError as exc:
        print("C2 audit setup error:", exc, file=sys.stderr)
        raise SystemExit(1) from exc
