"""G5: offline audit of rendered canonical entity and crawl-link graph.

G1-G4 validators remain authoritative for domain-specific fields.
This layer checks the cross-page graph, navigation and reviewed crawler
policy. It makes no network requests and cannot measure external indexing.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urljoin, urlsplit
import xml.etree.ElementTree as ET

from validate_artist_identity import ARTIST_ID, HOME, single_jsonld
from validate_semantic_catalog import PETA, signal_url, vial_url

PREFIX = "/AIphaD0ctrine/"
HOST = "aiphad0c.github.io"
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"


def expected_entities(vials, signals, tracks, records):
    result = {ARTIST_ID: "MusicGroup", PETA + "#album": "MusicAlbum"}
    for signal in signals:
        url = signal_url(signal["slug"])
        result[url + "#work"] = "MusicComposition"
        result[url + "#recording"] = "MusicRecording"
    for vial in vials:
        result[vial_url(vial["number"]) + "#collection"] = "MusicPlaylist"
    for track in tracks:
        result[PETA + "#recording-" + track["key"]] = "MusicRecording"
        if track["original_slug"] is None:
            result[PETA + "#work-" + track["key"]] = "MusicComposition"
    for slug in records:
        result[HOME + "videos/" + slug + "/#video"] = "VideoObject"
    return result


def entity_occurrences(value):
    if isinstance(value, dict):
        if "@id" in value:
            yield value
        for child in value.values():
            yield from entity_occurrences(child)
    elif isinstance(value, list):
        for child in value:
            yield from entity_occurrences(child)


def audit_graph(documents, expected):
    """Repeated typed references are legal; one typed definition on owner page."""
    errors = []
    definitions = Counter()
    references = 0
    for url, document in documents.items():
        for node in entity_occurrences(document):
            identifier = node["@id"]
            if not isinstance(identifier, str) or identifier not in expected:
                errors.append("G5: unknown or malformed entity ID on " + url)
                continue
            kind = node.get("@type")
            if kind is not None and kind != expected[identifier]:
                errors.append("G5: inconsistent entity type for " + identifier)
            owner = identifier.split("#", 1)[0]
            if url == owner and kind == expected[identifier]:
                definitions[identifier] += 1
            else:
                references += 1
    for identifier in sorted(expected):
        if definitions[identifier] != 1:
            errors.append(f"G5: expected one canonical entity definition for {identifier}; "
                          f"found {definitions[identifier]}")
    return errors, {
        "entity_ids_expected": len(expected),
        "entity_ids_defined_once": sum(definitions[k] == 1 for k in expected),
        "entity_reference_occurrences": references,
        **{"entity_" + kind: n for kind, n in Counter(expected.values()).items()},
    }


class PageScanner(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.identifiers = Counter()
        self.canonicals = []
        self.robots = []
        self.og_urls = []
        self.jsonld_blocks = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        identifier = values.get("id")
        if identifier:
            self.identifiers[identifier] += 1
        if tag == "a" and "href" in values:
            self.links.append(values.get("href"))
        if tag == "link" and "canonical" in (values.get("rel") or "").lower().split():
            self.canonicals.append(values.get("href"))
        if tag == "meta":
            key = (values.get("name") or values.get("property") or "").lower()
            if key == "robots" or key in {"googlebot", "bingbot", "oai-searchbot", "gptbot"}:
                self.robots.append((key, values.get("content") or ""))
            if key == "og:url":
                self.og_urls.append(values.get("content"))
        if tag == "script" and (values.get("type") or "").lower() == "application/ld+json":
            self.jsonld_blocks += 1


def local_destination(root, current, href):
    """Resolve archive-local links only; external destinations are not probed."""
    if not isinstance(href, str) or not href.strip():
        raise ValueError("empty link")
    if any(ord(c) < 32 for c in href) or "\\" in href:
        raise ValueError("malformed link")
    absolute = urljoin(current, href)
    parsed = urlsplit(absolute)
    if parsed.scheme not in {"https", "http", "mailto", "tel"}:
        raise ValueError("unsupported link scheme")
    if parsed.hostname != HOST:
        return None
    if parsed.scheme != "https" or parsed.netloc != HOST:
        raise ValueError("noncanonical archive host")
    path = unquote(parsed.path)
    if not path.startswith(PREFIX):
        raise ValueError("link escapes archive base path")
    suffix = path[len(PREFIX):]
    if any(part in {".", ".."} for part in suffix.split("/")) or "\\" in suffix:
        raise ValueError("invalid archive path")
    relative = PurePosixPath(suffix)
    if relative.is_absolute():
        raise ValueError("invalid absolute archive path")
    target = root.joinpath(relative)
    if not suffix or path.endswith("/"):
        target = target / "index.html"
    if not target.is_file() or not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("archive destination missing")
    canonical = HOME + suffix
    return canonical, target, unquote(parsed.fragment)


def audit_navigation(root, pages, indexable, graph_pages):
    """All canonical pages must be discoverable via static anchors from home."""
    errors = []
    scanned = {}
    documents = {}
    for url, path in pages.items():
        try:
            parser = PageScanner()
            parser.feed(path.read_text(encoding="utf-8"))
            parser.close()
            scanned[url] = parser
            if parser.canonicals != [url] or parser.og_urls != [url]:
                errors.append("G5: canonical/Open Graph URL mismatch on " + url)
            if any(n > 1 for n in parser.identifiers.values()):
                errors.append("G5: duplicate HTML ID on " + url)
            directives = [token.strip().lower() for _, text in parser.robots
                          for token in text.split(",")]
            if url in indexable and any(x in {"noindex", "none", "nofollow"} for x in directives):
                errors.append("G5: restrictive robots metadata on " + url)
            if url in graph_pages:
                if parser.jsonld_blocks != 1:
                    raise ValueError("expected one JSON-LD script")
                documents[url] = single_jsonld(path)
            elif parser.jsonld_blocks:
                errors.append("G5: unexpected entity block on " + url)
        except (OSError, ValueError) as exc:
            errors.append("G5: unable to inspect " + url + ": " + str(exc))
    edges = defaultdict(set)
    checked = 0
    for url, page in scanned.items():
        for href in page.links:
            try:
                local = local_destination(root, url, href)
                if local is None:
                    continue
                dest, target, fragment = local
                checked += 1
                if dest in pages:
                    edges[url].add(dest)
                elif target.suffix.lower() == ".html":
                    errors.append("G5: link to unregistered HTML page from " + url)
                if fragment and target.suffix.lower() == ".html":
                    other = scanned.get(dest)
                    if other is None or other.identifiers[fragment] != 1:
                        errors.append("G5: missing or nonunique local fragment on " + url)
            except (ValueError, OSError) as exc:
                errors.append("G5: invalid internal anchor on " + url + ": " + str(exc))
    reachable = set()
    queue = deque([HOME])
    while queue:
        url = queue.popleft()
        if url in reachable or url not in scanned:
            continue
        reachable.add(url)
        queue.extend(edges[url] - reachable)
    for url in sorted(indexable - reachable):
        errors.append("G5: indexable page not reachable by static anchors: " + url)
    return errors, documents, {"navigation_pages_scanned": len(scanned),
                               "internal_anchors_checked": checked,
                               "indexable_pages_reachable": len(indexable & reachable)}


def verification_sitemap_urls(source, root):
    """Recognize only matching static Google verification files already in source."""
    urls = set()
    for path in source.glob("google*.html"):
        if not re.fullmatch(r"google[0-9a-f]{16}\.html", path.name):
            continue
        expected = "google-site-verification: " + path.name
        output = root / path.name
        if (path.is_file() and output.is_file()
                and path.read_text(encoding="utf-8").strip() == expected
                and output.read_text(encoding="utf-8").strip() == expected):
            urls.add(HOME + path.name)
    return urls


def audit_crawl_policy(root, expected, has_videos, technical=None):
    """Validate the current simple reviewed policy, not arbitrary REP semantics.

    A future policy change requires an explicit reviewed contract update.
    Project-level robots.txt is not necessarily the effective origin policy.
    """
    errors = []
    try:
        lines = [line.split("#", 1)[0].strip() for line in
                 (root / "robots.txt").read_text(encoding="utf-8").splitlines()]
        directives = []
        for line in filter(None, lines):
            key, sep, value = line.partition(":")
            if not sep:
                raise ValueError("malformed robots directive")
            directives.append((key.strip().lower(), value.strip()))
        required = [("user-agent", "*"), ("allow", "/"), ("sitemap", HOME + "sitemap.xml")]
        if has_videos:
            required.append(("sitemap", HOME + "video-sitemap.xml"))
        if directives != required:
            errors.append("G5: robots policy differs from reviewed allow-all contract; review explicitly")
        doc = ET.parse(root / "sitemap.xml").getroot()
        if doc.tag != f"{{{NS}}}urlset":
            raise ValueError("unexpected sitemap root")
        urls = [(e.text or "").strip() for e in doc.findall(f"./{{{NS}}}url/{{{NS}}}loc")]
        if len(urls) != len(set(urls)):
            errors.append("G5: duplicate sitemap URL")
        # Existing static site-verification files are technical entries, not content.
        # All other extra entries fail closed, including noindex pages and assets.
        missing = expected - set(urls)
        unexpected = set(urls) - expected - (technical or set())
        if missing:
            errors.extend("G5: sitemap missing canonical page " + u for u in sorted(missing))
        if unexpected:
            errors.extend("G5: unregistered sitemap entry " + u for u in sorted(unexpected))
    except (OSError, ValueError, ET.ParseError) as exc:
        errors.append("G5: cannot validate crawl policy: " + str(exc))
    return errors
