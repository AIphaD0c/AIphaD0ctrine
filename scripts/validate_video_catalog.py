"""G4: reviewed video publication evidence and fail-closed rendered watch pages.

The public Jekyll video collection is an allowlist, not a pending queue.
Every document needs explicit reviewed evidence. Time alone never admits it.
Run source validation before rendering, then verify the exact rendered output.
No provider requests, release actions, or scheduled auto-publication.
"""
from __future__ import annotations

import re
from html import unescape
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

import yaml

from validate_artist_identity import ARTIST, ARTIST_ID, HOME, single_jsonld

FM = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
DURATION = re.compile(r"PT(?=\d)(?:\d+H)?(?:\d+M)?(?:\d+S)?")
UTC = timezone.utc
SITEMAP = "http://www.sitemaps.org/schemas/sitemap/0.9"
VIDEO_NS = "http://www.google.com/schemas/sitemap-video/1.1"
PLAYER = "https://www.youtube-nocookie.com/embed/"
WATCH = "https://www.youtube.com/watch?v="
FIELDS = {"layout", "title", "description", "video_id", "source_path",
          "parent_url", "about_id", "thumbnail_url", "upload_date",
          "public_verified_at", "visibility", "evidence_type", "evidence_url",
          "embed_verified", "thumbnail_verified"}
OPTIONAL = {"duration"}


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("expected quoted UTC timestamp")
    parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    if parsed.strftime("%Y-%m-%dT%H:%M:%SZ") != value:
        raise ValueError("noncanonical UTC timestamp")
    return parsed


def read_front(path):
    match = FM.match(path.read_text(encoding="utf-8"))
    if not match:
        raise ValueError("missing YAML front matter")
    meta = yaml.safe_load(match.group(1))
    if not isinstance(meta, dict):
        raise ValueError("invalid YAML mapping")
    return meta


def source_candidates(root):
    """Derive admissible IDs and related entities from reviewed canonical sources."""
    candidates = {}
    for path in sorted((root / "_signals").glob("*.md")):
        meta = read_front(path)
        video_id = meta.get("youtube_video_id")
        if not video_id:
            continue
        parent = "/signals/" + path.stem + "/"
        candidates["_signals/" + path.name] = {
            "video_id": video_id, "parent_url": parent,
            "about_id": HOME + parent.lstrip("/") + "#recording",
            "scheduled_at": meta.get("youtube_publish_at"),
        }
    # Bind the two known film destinations to the exact maintained PETA_FAB links.
    peta = (root / "peta-fab.md").read_text(encoding="utf-8")
    for label, video_id in re.findall(
            r"\[([^\]\n]+)\]\(https://youtu\.be/([A-Za-z0-9_-]{11})\)", peta):
        if label == "Watch the full PETA_FAB concert film":
            suffix = "#album"
        elif label == "Watch t&lt;0":
            suffix = "#recording-t-before-zero"
        else:
            continue
        candidates["peta-fab.md:" + suffix] = {
            "video_id": video_id, "parent_url": "/peta-fab/",
            "about_id": HOME + "peta-fab/" + suffix, "scheduled_at": None,
        }
    # Keep a canonical live-ID map independent of the approved watch records.
    # The visible table links to the indexable watch pages, once per live track.
    meta = read_front(root / "peta-fab.md")
    tracks = meta["transmission_tracks"]
    live_ids = meta.get("live_video_ids")
    if (not isinstance(live_ids, dict)
            or set(live_ids) != {track["key"] for track in tracks}
            or any(not isinstance(vid, str) or not VIDEO_ID.fullmatch(vid)
                   for vid in live_ids.values())):
        raise ValueError("PETA_FAB live video IDs must match canonical album keys")
    rows = re.findall(
        r"^\| ([^|\n]+) \| \[Watch live\]\(\{\{ '/videos/peta-fab-live-([a-z0-9-]+)/' \| relative_url \}\}\) \| "
        r"\[Short\]\(https://www\.youtube\.com/shorts/([A-Za-z0-9_-]{11})\) \| "
        r"\[Reel\]\(https://www\.instagram\.com/aiphad0c/reel/[A-Za-z0-9_-]+/\) \|$", peta, re.M)
    if [(unescape(label), key) for label, key, _ in rows] != [
            (track["title"], track["key"]) for track in tracks]:
        raise ValueError("PETA_FAB live media table must match canonical album order and keys")
    seen = {candidate["video_id"] for candidate in candidates.values()}
    for _, key, short_id in rows:
        video_id = live_ids[key]
        if video_id == short_id or video_id in seen or short_id in seen:
            raise ValueError("PETA_FAB live and Short IDs must be unique")
        seen.update((video_id, short_id))
        suffix = "#recording-" + key
        candidates["peta-fab.md:" + suffix + ":live"] = {
            "video_id": video_id, "parent_url": "/peta-fab/",
            "about_id": HOME + "peta-fab/" + suffix, "scheduled_at": None,
            "short_id": short_id,
        }
    return candidates


def record_errors(meta, candidate, now):
    if not isinstance(meta, dict) or not FIELDS <= set(meta) or set(meta) - FIELDS - OPTIONAL:
        return ["missing or unexpected video fields"]
    errors = []
    if meta["layout"] != "watch" or meta["visibility"] != "public":
        errors.append("watch page requires explicitly public video")
    if meta["evidence_type"] not in ("provider_public_verified", "carbon_public_playback_verified"):
        errors.append("reviewed public playback evidence required")
    if meta["embed_verified"] is not True or meta["thumbnail_verified"] is not True:
        errors.append("explicit embedding and thumbnail verification required")
    vid = meta["video_id"]
    if not isinstance(vid, str) or not VIDEO_ID.fullmatch(vid):
        return errors + ["invalid video ID"]
    if not candidate or any(meta[k] != candidate[k] for k in ("video_id", "parent_url", "about_id")):
        errors.append("video identity/relationship differs from canonical source")
    if meta["evidence_url"] != WATCH + vid:
        errors.append("evidence URL must be exact public YouTube watch destination")
    for key in ("title", "description"):
        value = meta[key]
        limit = 100 if key == "title" else 2048
        if (not isinstance(value, str) or not value.strip() or len(value) > limit
                or "<" in value.replace("t<0", "") or ">" in value):
            errors.append("invalid " + key)
    thumbnail = meta["thumbnail_url"]
    if (not isinstance(thumbnail, str) or not re.fullmatch(
            r"https://i\.ytimg\.com/vi/" + re.escape(vid) +
            r"/(?:default|mqdefault|hqdefault|sddefault|maxresdefault)\.jpg", thumbnail)):
        errors.append("thumbnail must be the reviewed stable image for this exact video")
    try:
        uploaded = timestamp(meta["upload_date"])
        observed = timestamp(meta["public_verified_at"])
        if not uploaded <= observed <= now:
            errors.append("publication and verification must be chronological and not future")
        if candidate and candidate.get("scheduled_at"):
            scheduled = timestamp(candidate["scheduled_at"])
            if uploaded < scheduled or observed < scheduled or now < scheduled:
                errors.append("scheduled video cannot be admitted before scheduled UTC release")
    except (ValueError, TypeError):
        errors.append("invalid or missing publication/verification UTC timestamp")
    if "duration" in meta:
        value = meta["duration"]
        if not isinstance(value, str) or not DURATION.fullmatch(value) or not any(
                int(x) > 0 for x in re.findall(r"\d+", value)):
            errors.append("invalid optional duration")
    return errors


def collect_records(root, now):
    errors, records = [], {}
    candidates = source_candidates(root)
    seen_ids = set()
    directory = root / "_videos"
    if not directory.is_dir():
        return {}, candidates, ["G4: missing reviewed video collection"]
    for path in sorted(directory.iterdir()):
        if path.name == ".gitkeep":
            continue
        if not path.is_file() or path.suffix != ".md" or not SLUG.fullmatch(path.stem):
            errors.append("G4: unexpected video collection entry " + path.name)
            continue
        try:
            meta = read_front(path)
            source_path = meta.get("source_path")
            candidate = candidates.get(source_path) if isinstance(source_path, str) else None
            problems = record_errors(meta, candidate, now)
            if problems:
                errors.extend(f"G4: {path.name}: {p}" for p in problems)
                continue
            if meta["video_id"] in seen_ids:
                errors.append("G4: duplicate video identifier")
                continue
            seen_ids.add(meta["video_id"])
            records[path.stem] = meta
        except (OSError, ValueError, yaml.YAMLError) as exc:
            errors.append(f"G4: {path.name}: {exc}")
    return records, candidates, errors


def expected_video(slug, meta):
    url = HOME + "videos/" + slug + "/"
    obj = {"@context": "https://schema.org", "@type": "VideoObject",
           "@id": url + "#video", "url": url, "name": meta["title"],
           "description": meta["description"], "thumbnailUrl": meta["thumbnail_url"],
           "uploadDate": meta["upload_date"], "embedUrl": PLAYER + meta["video_id"],
           "creator": {"@id": ARTIST_ID, "@type": "MusicGroup", "name": ARTIST},
           "about": {"@id": meta["about_id"]}}
    if "duration" in meta:
        obj["duration"] = meta["duration"]
    return obj


class PlayerParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.players = []
        self.canonicals = []
        self.robots = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "iframe":
            self.players.append(values.get("src"))
        if tag == "link" and values.get("rel") == "canonical":
            self.canonicals.append(values.get("href"))
        if tag == "meta" and values.get("name") == "robots":
            self.robots.append(values.get("content", ""))
        if tag == "a":
            self.links.append(values.get("href"))


def rendered_errors(built, records, candidates):
    errors = []
    expected_urls = {HOME + "videos/" + slug + "/" for slug in records}
    actual_paths = {p.parent.name for p in (built / "videos").glob("*/index.html")}
    if actual_paths != set(records):
        errors.append("G4: rendered watch-page set differs from approved records")
    approved_ids = {m["video_id"] for m in records.values()}
    blocked_ids = {m["video_id"] for m in candidates.values()
                   if m["scheduled_at"] and m["video_id"] not in approved_ids}
    for path in built.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".html", ".xml", ".json", ".js", ".txt"}:
            body = path.read_text(encoding="utf-8")
            if any(vid in body for vid in blocked_ids):
                errors.append(f"G4: unapproved scheduled video ID exposed in {path.relative_to(built)}")
    for slug, meta in records.items():
        path = built / "videos" / slug / "index.html"
        try:
            expected = expected_video(slug, meta)
            if single_jsonld(path) != expected:
                errors.append(f"G4: {slug}: VideoObject mismatch")
            parser = PlayerParser()
            parser.feed(path.read_text(encoding="utf-8"))
            if (parser.players != [expected["embedUrl"]]
                    or parser.canonicals != [expected["url"]]
                    or any("noindex" in value.lower() for value in parser.robots)
                    or WATCH + meta["video_id"] not in parser.links
                    or "/AIphaD0ctrine" + meta["parent_url"] not in parser.links):
                errors.append(f"G4: {slug}: missing player, canonical or navigation")
            parent = built / meta["parent_url"].lstrip("/") / "index.html"
            parent_parser = PlayerParser()
            parent_parser.feed(parent.read_text(encoding="utf-8"))
            if "/AIphaD0ctrine/videos/" + slug + "/" not in parent_parser.links:
                errors.append(f"G4: {slug}: missing parent backlink")
            short_id = candidates[meta['source_path']].get('short_id') if meta['source_path'] in candidates else None
            if short_id:
                short_url = 'https://www.youtube.com/shorts/' + short_id
                if short_url not in parser.links or short_url not in parent_parser.links:
                    errors.append(f'J3: {slug}: missing related Short link')
        except (OSError, ValueError) as exc:
            errors.append(f"G4: {slug}: {exc}")
    try:
        doc = ET.parse(built / "video-sitemap.xml").getroot()
        if doc.tag != f"{{{SITEMAP}}}urlset":
            raise ValueError("invalid video sitemap root")
        rows = list(doc)
        urls = []
        for row in rows:
            loc = row.findtext(f"{{{SITEMAP}}}loc")
            urls.append(loc)
            slug = next((s for s in records if HOME + "videos/" + s + "/" == loc), None)
            if slug is None:
                errors.append("G4: unapproved video sitemap URL")
                continue
            m = records[slug]
            videos = row.findall(f"{{{VIDEO_NS}}}video")
            expected = {"thumbnail_loc": m["thumbnail_url"], "title": m["title"],
                        "description": m["description"], "player_loc": PLAYER + m["video_id"],
                        "publication_date": m["upload_date"]}
            if len(videos) != 1 or {x.tag: x.text for x in videos[0]} != {
                    f"{{{VIDEO_NS}}}{k}": v for k, v in expected.items()}:
                errors.append(f"G4: {slug}: video sitemap metadata mismatch")
        if len(urls) != len(expected_urls) or set(urls) != expected_urls:
            errors.append("G4: video sitemap set mismatch")
        main = ET.parse(built / "sitemap.xml").getroot()
        watch_urls = {x.text for x in main.iter(f"{{{SITEMAP}}}loc")
                      if x.text and x.text.startswith(HOME + "videos/")}
        if watch_urls != expected_urls:
            errors.append("G4: main sitemap watch-page set mismatch")
        robots = (built / "robots.txt").read_text(encoding="utf-8")
        advertised = "Sitemap: " + HOME + "video-sitemap.xml" in robots
        if advertised != bool(records):
            errors.append("G4: advertise video sitemap only when populated")
    except (OSError, ET.ParseError, ValueError) as exc:
        errors.append(f"G4: invalid sitemap evidence: {exc}")
    return errors


def validate_videos(source: Path, built: Path | None, now=None):
    try:
        records, candidates, errors = collect_records(source, now or datetime.now(UTC))
        if built is not None and not errors:
            errors.extend(rendered_errors(built, records, candidates))
        return errors
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return [f"G4: invalid source: {exc}"]
