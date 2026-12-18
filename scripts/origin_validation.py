"""J7: compare already downloaded origin files with the reviewed Pages sources."""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from audit_machine_readability import verification_sitemap_urls
from validate_semantic_catalog import HOME, PETA, signal_url, vial_url
from validate_video_catalog import PLAYER, SITEMAP, VIDEO_NS, read_front

SM = "{" + SITEMAP + "}"
V = "{" + VIDEO_NS + "}"
MAPS = {HOME + name for name in ("sitemap.xml", "video-sitemap.xml")}
ERROR_CODES = frozenset({
    "robots:encoding", "robots:directives", "robots:sitemaps",
    "video:metadata", "video:watch_pages",
    *(f"{name}:{reason}" for name in ("main", "video") for reason in
      ("xml", "structure", "empty", "duplicate", "missing", "unexpected")),
})


def _finding(code, values):
    """Keep incident identity stable across order changes. Never echo remote data."""
    digest = hashlib.sha256("\0".join(sorted(values)).encode("utf-8")).hexdigest()
    return code + ":" + digest[:12]


def _robots(data, errors):
    try:
        lines = data.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        errors.add("robots:encoding")
        return
    urls = []
    for line in lines:
        line = line.partition("#")[0].strip()
        if not line:
            continue
        key, sep, value = line.partition(":")
        if not sep or key.strip().lower() != "sitemap":
            errors.add("robots:directives")
        else:
            urls.append(value.strip())
    if len(urls) != len(MAPS) or set(urls) != MAPS:
        errors.add(_finding("robots:sitemaps", urls))


def _matches_video(row, meta):
    videos = row.findall(V + "video")
    expected = {V + "thumbnail_loc": meta["thumbnail_url"], V + "title": meta["title"],
                V + "description": meta["description"], V + "player_loc": PLAYER + meta["video_id"],
                V + "publication_date": meta["upload_date"]}
    return (len(videos) == 1 and len(videos[0]) == len(expected)
            and all(not len(field) for field in videos[0])
            and {field.tag: field.text for field in videos[0]} == expected)


def _parse(name, data, videos, errors):
    try:
        text = data.decode("utf-8-sig")
        # Reject declarations before parsing, including UTF-16/32 disguised as UTF-8.
        if "\x00" in text or "<!DOCTYPE" in text or "<!ENTITY" in text:
            raise ValueError("unsafe XML")
        tree = ET.fromstring(text)
    except (ValueError, ET.ParseError):
        errors.add(name + ":xml")
        return None
    if tree.tag != SM + "urlset":
        errors.add(name + ":structure")
        return None
    if not len(tree):
        errors.add(name + ":empty")
        return None
    urls, duplicates, bad_video = set(), set(), set()
    for row in tree:
        loc = row.findall(SM + "loc")
        if (row.tag != SM + "url" or len(loc) != 1 or len(loc[0])
                or not (url := (loc[0].text or "").strip())):
            errors.add(name + ":structure")
            return None
        if url in urls:
            duplicates.add(url)
        urls.add(url)
        if name == "video" and url in videos and not _matches_video(row, videos[url]):
            bad_video.add(url)
    if duplicates:
        errors.add(_finding(name + ":duplicate", duplicates))
    if bad_video:
        errors.add(_finding("video:metadata", bad_video))
    return urls


def validate(root: Path, documents: dict[str, bytes]) -> tuple[dict[str, int], list[str]]:
    """The caller bounds response sizes and omits failed HTTP requests."""
    errors = set()
    if "robots" in documents:
        _robots(documents["robots"], errors)
    if not {"main", "video"}.intersection(documents):
        return {}, sorted(errors)

    # C1 has already validated the checkout. Use G4/G5 identities, never fixed counts.
    videos = {HOME + "videos/" + p.stem + "/": read_front(p)
              for p in (root / "_videos").glob("*.md")}
    expected = {HOME, HOME + "about/", HOME + "lyrics/", PETA, *videos}
    expected.update(signal_url(p.stem) for p in (root / "_signals").glob("*.md"))
    expected.update(vial_url(p.stem[4:]) for p in root.glob("vial*.md")
                    if re.fullmatch(r"vial[0-9]+", p.stem))
    found = {}
    for name, required in (("main", expected), ("video", set(videos))):
        if name not in documents:
            continue
        urls = _parse(name, documents[name], videos, errors)
        if urls is None:
            continue
        found[name] = urls
        if required - urls:
            errors.add(_finding(name + ":missing", required - urls))
        optional = verification_sitemap_urls(root, root) if name == "main" else set()
        if urls - required - optional:
            errors.add(_finding(name + ":unexpected", urls - required - optional))
    if "main" in found and "video" in found:
        watch = {url for url in found["main"] if url.startswith(HOME + "videos/")}
        if watch != found["video"]:
            errors.add(_finding("video:watch_pages", watch ^ found["video"]))
    return {name: len(urls) for name, urls in found.items()}, sorted(errors)
