#!/usr/bin/env python3
"""Check canonical signal metadata, stable lyrics, built pages, and music links."""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

import yaml

from validate_artist_identity import validate_identity
from validate_platform_connectivity import validate_connectivity
from validate_semantic_catalog import validate_semantics
from validate_video_catalog import validate_videos

BASE_URL = "https://aiphad0c.github.io/AIphaD0ctrine/"
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
YOUTUBE_VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
FM_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)
SCRIPT_RE = re.compile(
    r'<script\s+type="application/ld\+json"\s*>(.*?)</script>', re.DOTALL
)
DETAILS_RE = re.compile(r'<details\s+class="signal"')
OPTIONAL_LINKS = {
    "soundcloud_url": "soundcloud.com",
    "apple_music_url": "music.apple.com",
    "spotify_url": "open.spotify.com",
}


def source_catalog(root: Path) -> tuple[list[dict], list[dict], list[str]]:
    errors: list[str] = []
    data_file = root / "_data" / "vials.yml"
    try:
        vials = yaml.safe_load(data_file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return [], [], [f"Cannot read _data/vials.yml: {exc}"]
    if not isinstance(vials, list) or not vials:
        return [], [], ["_data/vials.yml must be a nonempty YAML list"]

    vial_ids: set[int] = set()
    for entry in vials:
        if not isinstance(entry, dict):
            errors.append("VIAL metadata entry is not a mapping")
            continue
        num = entry.get("number")
        if type(num) is not int or num < 1 or num in vial_ids:
            errors.append(f"Invalid or duplicate VIAL number: {num!r}")
            continue
        vial_ids.add(num)
        cover = entry.get("cover")
        if not isinstance(cover, str) or not cover.startswith("/assets/images/"):
            errors.append(f"VIAL.{num}: missing or invalid cover")
        elif not (root / cover.lstrip("/")).is_file():
            errors.append(f"VIAL.{num}: missing original cover {cover}")
        check_url(entry.get("soundcloud_url"), "soundcloud.com", f"VIAL.{num}", errors)
        if not (root / f"vial{num}.md").is_file():
            errors.append(f"VIAL.{num}: missing legacy-compatible vial{num}.md page")

    signals: list[dict] = []
    used_orders: dict[int, set[int]] = defaultdict(set)
    used_slugs: set[str] = set()
    source_files = sorted((root / "_signals").glob("*.md"))
    if not source_files:
        errors.append("No canonical _signals/*.md entries found")
    for path in source_files:
        text = path.read_text(encoding="utf-8")
        match = FM_RE.match(text)
        if not match:
            errors.append(f"{path.name}: missing YAML front matter")
            continue
        try:
            meta = yaml.safe_load(match.group(1))
        except yaml.YAMLError as exc:
            errors.append(f"{path.name}: invalid front matter: {exc}")
            continue
        if not isinstance(meta, dict):
            errors.append(f"{path.name}: front matter is not a mapping")
            continue
        title, vial, order = meta.get("title"), meta.get("vial"), meta.get("order")
        slug = path.stem
        body = text[match.end():].strip()
        if not SLUG_RE.fullmatch(slug) or slug in used_slugs:
            errors.append(f"{path.name}: invalid or duplicate slug")
        used_slugs.add(slug)
        if not isinstance(title, str) or not title.strip():
            errors.append(f"{path.name}: missing title")
        if type(vial) is not int or vial not in vial_ids:
            errors.append(f"{path.name}: invalid VIAL reference: {vial!r}")
            continue
        if type(order) is not int or order < 1 or order in used_orders[vial]:
            errors.append(f"{path.name}: invalid or duplicate track order {order!r}")
        used_orders[vial].add(order)
        if meta.get("layout") != "signal":
            errors.append(f"{path.name}: layout must be signal")
        status = meta.get("lyrics_status")
        if status not in {"archived", "not_archived", "instrumental"}:
            errors.append(f"{path.name}: unknown lyrics_status")
        elif (status == "archived") != bool(body):
            errors.append(f"{path.name}: lyrics_status does not match lyric body")
        youtube_video_id = meta.get("youtube_video_id")
        if "youtube_video_id" in meta and (
            not isinstance(youtube_video_id, str)
            or not YOUTUBE_VIDEO_ID_RE.fullmatch(youtube_video_id)
        ):
            errors.append(f"{path.name}/youtube_video_id: expected an 11-character YouTube video ID")
        if "youtube_publish_at" in meta:
            publish_at = meta["youtube_publish_at"]
            if not youtube_video_id:
                errors.append(f"{path.name}/youtube_publish_at: a YouTube video ID is required")
            try:
                date = datetime.strptime(publish_at, "%Y-%m-%dT%H:%M:%SZ")
                if date.strftime("%Y-%m-%dT%H:%M:%SZ") != publish_at:
                    raise ValueError("Non-canonical timestamp")
            except (TypeError, ValueError):
                errors.append(f"{path.name}/youtube_publish_at: expected UTC YYYY-MM-DDTHH:MM:SSZ")
        for key, domain in OPTIONAL_LINKS.items():
            value = meta.get(key)
            if value is not None and value != "":
                check_url(value, domain, f"{path.name}/{key}", errors)
        signals.append({"slug": slug, "title": title, "vial": vial,
                        "order": order, "body": body, "status": status})

    for n in vial_ids:
        orders = used_orders.get(n, set())
        if sorted(orders) != list(range(1, len(orders) + 1)):
            errors.append(f"VIAL.{n}: track orders must be consecutive, starting at 1")
        if not orders:
            errors.append(f"VIAL.{n}: no songs present")
    return vials, signals, errors


def check_url(value: object, domain: str, where: str, errors: list[str]) -> None:
    if not isinstance(value, str) or not value:
        errors.append(f"{where}: missing URL")
        return
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (host == domain or host.endswith("." + domain)):
        errors.append(f"{where}: URL must be HTTPS on {domain}")


class TextExtractor(HTMLParser):
    """Read text from compiled HTML without regex-based tag sanitization."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def plain_text(markup: str) -> str:
    parser = TextExtractor()
    parser.feed(markup)
    parser.close()
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def built_catalog(built: Path, vials: list[dict], signals: list[dict]) -> list[str]:
    errors: list[str] = []
    expected_urls: set[str] = set()
    by_vial: dict[int, list[dict]] = defaultdict(list)
    for signal in signals:
        by_vial[signal["vial"]].append(signal)
        slug = signal["slug"]
        path = built / "signals" / slug / "index.html"
        canonical = BASE_URL + "signals/" + slug + "/"
        expected_urls.add(canonical)
        if not path.is_file():
            errors.append(f"Missing individual signal page: {path}")
            continue
        text = path.read_text(encoding="utf-8")
        if f'<link rel="canonical" href="{canonical}">' not in text:
            errors.append(f"{slug}: missing canonical URL")
        if plain_text(signal["title"]) not in plain_text(text):
            errors.append(f"{slug}: missing signal title")
        if "MusicRecording" not in text:
            errors.append(f"{slug}: missing MusicRecording structured data")
        else:
            match = SCRIPT_RE.search(text)
            if match:
                try:
                    record = json.loads(match.group(1))
                    if record.get("name") != signal["title"]:
                        errors.append(f"{slug}: schema.org title mismatch")
                    if record.get("url") != canonical:
                        errors.append(f"{slug}: schema.org URL mismatch")
                except json.JSONDecodeError as exc:
                    errors.append(f"{slug}: invalid JSON-LD: {exc}")
            else:
                errors.append(f"{slug}: structured-data script absent")
        if signal["status"] == "archived":
            lines = [line.strip() for line in signal["body"].splitlines() if line.strip()]
            plain = plain_text(text)
            for lyric in (lines[0], lines[-1]):
                if plain_text(lyric) not in plain:
                    errors.append(f"{slug}: missing lyric excerpt {lyric[:40]!r}")
        elif signal["status"] == "instrumental":
            if "Instrumental — no lyrics." not in text:
                errors.append(f"{slug}: missing truthful instrumental indicator")
        elif "Lyrics not archived" not in text:
            errors.append(f"{slug}: missing truthful empty-lyrics indicator")

    for entry in vials:
        num = entry["number"]
        page = built / f"vial{num}.html"
        if not page.is_file():
            errors.append(f"VIAL.{num}: missing built page")
            continue
        text = page.read_text(encoding="utf-8")
        expected_count = len(by_vial[num])
        actual_count = len(DETAILS_RE.findall(text))
        if expected_count != actual_count:
            errors.append(f"VIAL.{num}: {actual_count} accordions, expected {expected_count}")
        for signal in by_vial[num]:
            uri = "/AIphaD0ctrine/signals/" + signal["slug"] + "/"
            if f'href="{uri}"' not in text:
                errors.append(f"VIAL.{num}: missing link to {signal['slug']}")
            if signal["status"] == "archived":
                first_line = next((s.strip() for s in signal["body"].splitlines() if s.strip()), "")
                if plain_text(first_line) not in plain_text(text):
                    errors.append(f"VIAL.{num}: missing lyrics for {signal['slug']}")

    home = built / "index.html"
    listing = built / "lyrics" / "index.html"
    if not home.is_file():
        errors.append(f"Missing catalog listing: {home}")
    else:
        text = home.read_text(encoding="utf-8")
        for section in ("annual-iterations", "lyrics"):
            if f'href="/AIphaD0ctrine/{section}/"' not in text:
                errors.append(f"index.html: missing {section} link")

    if not listing.is_file():
        errors.append(f"Missing catalog listing: {listing}")
    else:
        text = listing.read_text(encoding="utf-8")
        for signal in signals:
            if f'/AIphaD0ctrine/signals/{signal["slug"]}/' not in text:
                errors.append(f"lyrics/index.html: missing {signal['slug']} link")

    sitemap = built / "sitemap.xml"
    try:
        doc = ET.parse(sitemap)
        urls = {e.text.strip() for e in doc.iter() if e.tag.endswith("}loc") and e.text}
        for url in expected_urls:
            if url not in urls:
                errors.append(f"Sitemap missing signal: {url}")
    except (OSError, ET.ParseError) as exc:
        errors.append(f"Cannot verify signal sitemap: {exc}")

    actual_pages = list((built / "signals").glob("*/index.html"))
    if len(actual_pages) != len(signals):
        errors.append(f"Generated {len(actual_pages)} signal pages, expected {len(signals)}")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("."))
    parser.add_argument("--built", type=Path, help="Compiled site root for output verification")
    args = parser.parse_args()
    vials, signals, errors = source_catalog(args.source)
    errors.extend(validate_identity(args.source, args.built, signals))
    if not errors:
        errors.extend(validate_semantics(args.source, args.built, vials, signals))
    if not errors:
        errors.extend(validate_videos(args.source, args.built))
    if args.built and not errors:
        errors.extend(built_catalog(args.built, vials, signals))
        errors.extend(validate_connectivity(args.source, args.built))
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if errors:
        raise SystemExit(1)
    print(f"PASS: {len(signals)} canonical signals across {len(vials)} VIALs"
          + (" and all compiled catalog pages" if args.built else ""))


if __name__ == "__main__":
    main()
