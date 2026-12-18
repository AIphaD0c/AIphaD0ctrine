#!/usr/bin/env python3
"""C1: deterministic, read-only public music link checks; no catalog edits.

HTTP reachability is not proof of streaming availability or search indexing.
Only repeated public GET 404/410 results from separate runs create alerts.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import ssl
import sys
import time
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import yaml

import origin_monitor
from validate_catalog import FM_RE

PROVIDERS = {
    "soundcloud": ("soundcloud.com",),
    "spotify": ("open.spotify.com",),
    "apple_music": ("music.apple.com",),
    "youtube": ("youtube.com", "youtu.be"),
}
TRACK_KEYS = {
    "soundcloud_url": "soundcloud",
    "spotify_url": "spotify",
    "apple_music_url": "apple_music",
}
TRACK_PLATFORMS = ("soundcloud", "spotify", "apple_music")
USER_AGENT = "AIphaD0ctrine-C1-LinkMonitor/1.0 (+https://github.com/AIphaD0c/AIphaD0ctrine)"
MAX_REDIRECTS = 5


@dataclass(frozen=True)
class Target:
    id: str
    scope: str
    name: str
    platform: str
    url: str


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def trusted_url(url: object, platform: str) -> bool:
    """A strict HTTPS domain allowlist, including redirects (prevents SSRF)."""
    if not isinstance(url, str) or not url or platform not in PROVIDERS:
        return False
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or not host or parts.username or parts.password:
        return False
    if port not in (None, 443) or not parts.path or parts.path == "/":
        return False
    return any(host == d or host.endswith("." + d) for d in PROVIDERS[platform])


def load_targets(root: Path) -> tuple[list[Target], dict]:
    """Collect only explicitly registered URLs, and quantify unregistered slots."""
    vials = yaml.safe_load((root / "_data" / "vials.yml").read_text(encoding="utf-8"))
    artist = yaml.safe_load((root / "_data" / "artist_platforms.yml").read_text(encoding="utf-8"))
    if not isinstance(vials, list) or not isinstance(artist, dict):
        raise ValueError("Invalid VIAL or artist platform YAML")
    profiles = artist.get("profiles")
    if not isinstance(profiles, dict):
        raise ValueError("artist_platforms.yml requires profiles mapping")

    targets: list[Target] = []
    coverage: Counter[str] = Counter()
    seen: set[str] = set()

    def register(item: Target) -> None:
        if item.id in seen:
            raise ValueError("Duplicate monitored link ID: " + item.id)
        if not trusted_url(item.url, item.platform):
            raise ValueError(f"{item.id}: HTTPS URL must be hosted by registered {item.platform} provider")
        seen.add(item.id)
        targets.append(item)
        coverage["registered_" + item.platform] += 1

    # G1 identity metadata may contain more profiles than C1 is authorized to probe.
    # Preserve the old behaviour for legacy fixtures/registries without a scope list.
    for platform in profiles:
        if platform not in PROVIDERS and platform != "instagram":
            raise ValueError(f"Unknown artist profile platform: {platform}")
    monitored = artist.get("c1_monitored_profiles", list(profiles))
    if (not isinstance(monitored, list)
            or any(not isinstance(p, str) or p not in profiles or p not in PROVIDERS
                   for p in monitored)
            or len(monitored) != len(set(monitored))):
        raise ValueError("Invalid C1 monitored artist profile scope")
    for platform in monitored:
        url = profiles[platform]
        if url:
            register(Target("artist:" + platform, "artist", "AIphaD0c", platform, url))
    coverage["registered_artist_profiles"] = sum(bool(url) for url in profiles.values())
    coverage["monitored_artist_profiles"] = sum(t.scope == "artist" for t in targets)
    coverage["unmonitored_artist_profiles"] = (
        coverage["registered_artist_profiles"] - coverage["monitored_artist_profiles"])
    for row in vials:
        if not isinstance(row, dict) or type(row.get("number")) is not int:
            raise ValueError("Invalid VIAL number in registry")
        number = row["number"]
        url = row.get("soundcloud_url")
        if url:
            register(Target(f"vial:{number}:soundcloud", "vial", f"VIAL.{number}", "soundcloud", url))

    songs = sorted((root / "_signals").glob("*.md"))
    if not songs:
        raise ValueError("No canonical signals found")
    for song in songs:
        source = song.read_text(encoding="utf-8")
        match = FM_RE.match(source)
        if not match:
            raise ValueError("Missing YAML front matter: " + song.name)
        meta = yaml.safe_load(match.group(1))
        if not isinstance(meta, dict):
            raise ValueError("Invalid signal metadata: " + song.name)
        for key, platform in TRACK_KEYS.items():
            url = meta.get(key)
            if url:
                register(Target("signal:" + song.stem + ":" + platform, "signal",
                                str(meta.get("title") or song.stem), platform, url))
                coverage["tracks_with_" + platform] += 1
    coverage["vials"] = len(vials)
    coverage["signals"] = len(songs)
    coverage["registered_links"] = len(targets)
    coverage["track_unregistered_soundcloud"] = len(songs) - coverage["tracks_with_soundcloud"]
    coverage["track_unregistered_apple_music"] = len(songs) - coverage["tracks_with_apple_music"]
    coverage["track_unregistered_spotify"] = len(songs) - coverage["tracks_with_spotify"]
    return sorted(targets, key=lambda x: x.id), dict(coverage)


def single_request(url: str, method: str, timeout: float = 12.0) -> tuple[int, str]:
    """Never auto-follow redirects or download a full audio/media object."""
    opener = build_opener(NoRedirect())
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.2",
        "Accept-Encoding": "identity",
    }
    if method == "GET":
        headers["Range"] = "bytes=0-2047"
    request = Request(url, method=method, headers=headers)
    try:
        with opener.open(request, timeout=timeout) as response:
            if method == "GET":
                response.read(1024)
            return response.status, response.headers.get("Location", "")
    except HTTPError as exc:
        try:
            return exc.code, exc.headers.get("Location", "")
        finally:
            exc.close()


def probe(url: str, platform: str, *, requester=single_request) -> dict:
    """GET confirms HEAD failures; 403/429 are never classified as broken."""
    if not trusted_url(url, platform):
        return {"status": "invalid", "http_status": None,
                "final_url": url, "detail": "Provider URL not allowed"}

    current = url
    visited: set[str] = set()
    redirects = 0
    method = "HEAD"
    attempted_get = False

    for _ in range(12):
        if current in visited and method == "HEAD":
            return {"status": "uncertain", "http_status": None,
                    "final_url": current, "detail": "Redirect loop"}
        if method == "HEAD":
            visited.add(current)
        try:
            status, location = requester(current, method)
        except (OSError, URLError, TimeoutError, ssl.SSLError, socket.timeout) as exc:
            return {"status": "transient", "http_status": None,
                    "final_url": current, "detail": type(exc).__name__}

        if status in (301, 302, 303, 307, 308):
            if not location or redirects >= MAX_REDIRECTS:
                return {"status": "uncertain", "http_status": status,
                        "final_url": current, "detail": "Redirect missing or too many redirects"}
            candidate = urljoin(current, location)
            if not trusted_url(candidate, platform):
                return {"status": "uncertain", "http_status": status,
                        "final_url": current, "detail": "Redirect outside provider domain"}
            if candidate in visited:
                return {"status": "uncertain", "http_status": status,
                        "final_url": current, "detail": "Redirect loop"}
            current = candidate
            redirects += 1
            continue
        if status in (403, 404, 405, 410, 501) and not attempted_get:
            method, attempted_get = "GET", True
            visited.clear()
            continue
        if 200 <= status < 300:
            path = urlsplit(current).path.lower()
            if any(part in path for part in ("/login", "/signin", "/consent", "/accounts/login")):
                return {"status": "restricted", "http_status": status,
                        "final_url": current, "detail": "Redirect to authentication/consent"}
            return {"status": "reachable", "http_status": status,
                    "final_url": current,
                    "detail": "HTTP reachable; media and regional availability not verified"}
        if status in (404, 410) and attempted_get:
            return {"status": "not_found", "http_status": status,
                    "final_url": current, "detail": "GET also returned not found"}
        if status in (401, 403, 407, 429):
            return {"status": "restricted", "http_status": status,
                    "final_url": current, "detail": "Authentication, bot restriction or rate limit"}
        if status in (408, 425) or 500 <= status < 600:
            return {"status": "transient", "http_status": status,
                    "final_url": current, "detail": "Temporary provider/server response"}
        return {"status": "uncertain", "http_status": status,
                "final_url": current, "detail": "Inconclusive HTTP response"}
    return {"status": "uncertain", "http_status": None,
            "final_url": current, "detail": "Probe limit exceeded"}


def build_report(targets: list[Target], coverage: dict, previous: dict | None,
                 *, offline: bool = False, requester=single_request) -> dict:
    old = {r["id"]: r for r in (previous or {}).get("results", []) if "id" in r}
    rows: list[dict] = []
    for item in targets:
        checked = ({"status": "not_checked", "http_status": None,
                    "final_url": item.url, "detail": "Offline metadata validation"}
                   if offline else probe(item.url, item.platform, requester=requester))
        row = dict(asdict(item), **checked)
        old_row = old.get(item.id)
        row["url_changed"] = bool(old_row and old_row.get("url") != item.url)
        row["confirmed_missing"] = bool(
            row["status"] == "not_found"
            and old_row
            and old_row.get("url") == item.url
            and old_row.get("status") in ("not_found", "confirmed_missing")
        )
        row["recovered"] = bool(
            row["status"] == "reachable"
            and old_row
            and old_row.get("url") == item.url
            and old_row.get("status") in ("not_found", "confirmed_missing")
        )
        rows.append(row)
    statuses = dict(Counter(x["status"] for x in rows))
    return {
        "schema_version": 1,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "offline" if offline else "live",
        "coverage": coverage,
        "counts": statuses,
        "results": rows,
        "summary": {
            "confirmed_missing": sum(bool(x["confirmed_missing"]) for x in rows),
            "new_not_found": sum(x["status"] == "not_found" and not x["confirmed_missing"] for x in rows),
            "registered_links": len(rows),
            "changed_urls": sum(bool(x["url_changed"]) for x in rows),
            "recovered": sum(bool(x["recovered"]) for x in rows),
        },
    }


def md_cell(value: object) -> str:
    return str(value).replace("|", r"\|").replace("\n", " ").replace("\r", " ")


def render_markdown(report: dict) -> str:
    cov, summary = report["coverage"], report["summary"]
    lines = [
        "# AIphaD0ctrine — C1 release/link monitor",
        "",
        f"Checked: {report['checked_at_utc']} · Mode: {report['mode']}",
        "",
        f"Registered links: **{summary['registered_links']}** · "
        f"Repeated public 404/410: **{summary['confirmed_missing']}** · "
        f"First observations of 404/410: **{summary['new_not_found']}**",
        "",
        f"Catalog coverage: {cov['signals']} signals / {cov['vials']} VIALs.",
        "Artist profile registry / monitored / outside current probe scope: "
        + " / ".join(str(cov.get(k, "unknown")) for k in (
            "registered_artist_profiles", "monitored_artist_profiles",
            "unmonitored_artist_profiles")) + ". Unmonitored is not missing.",
        "",
        "**Unregistered per-track destinations (not broken-link findings):** "
        + ", ".join(f"{p}: {cov['track_unregistered_' + p]}"
                    for p in TRACK_PLATFORMS) + ".",
        "",
        "| Source | Platform | Result | HTTP | Destination |",
        "|---|---|---|---:|---|",
    ]
    for row in report["results"]:
        status = row["status"] + (" (repeated)" if row["confirmed_missing"] else "")
        lines.append("| " + " | ".join([
            md_cell(row["name"]), md_cell(row["platform"]),
            md_cell(status), md_cell(row["http_status"] or "—"),
            f"[link]({row['url']})"  # URL is strictly provider-allowlisted
        ]) + " |")
    lines += [
        "",
        "**Interpretation:** HTTP reachability does not establish music playback, "
        "geographic rights, service indexing, playlist inclusion or a valid distribution.",
        "401/403/429, timeouts and provider restrictions are **uncertain**, never automatic takedown claims.",
        "GitHub Issues are raised only after public GET 404/410 is independently repeated "
        "on the same URL in another run. The catalog is never edited by the monitor.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, default=Path("c1-report"))
    parser.add_argument("--previous", type=Path, default=None)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    targets, coverage = load_targets(args.root)
    previous = None
    if args.previous and args.previous.is_file():
        previous = json.loads(args.previous.read_text(encoding="utf-8"))
    # Keep the origin sample independent of the slower streaming providers.
    origin = {}
    if not args.offline:
        origin_monitor.attach(origin, previous, args.root, os.environ)
        if "j7_origin" in origin:
            print("J7_ORIGIN " + json.dumps(origin["j7_origin"], sort_keys=True,
                                            separators=(",", ":")), flush=True)
    report = build_report(targets, coverage, previous, offline=args.offline)
    report.update(origin)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "link-status.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    markdown = render_markdown(report)
    if "j7_origin" in report:
        markdown += origin_monitor.summary(report["j7_origin"])
    (args.output / "summary.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(markdown + "\n")
    # Public access blocks and network errors do not fail site deployment.
    # Structural metadata errors, however, always fail this tool.


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, yaml.YAMLError, json.JSONDecodeError) as error:
        print("C1 ERROR:", error, file=sys.stderr)
        raise SystemExit(1) from error
