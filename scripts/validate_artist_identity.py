"""G1: validate the artist identity registry and rendered entity references.

Only public, explicitly registered profile URLs may enter sameAs. Structural
validation is not a live provider identity, ownership, or indexation check.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import yaml

ARTIST = "AIphaD0c"
HOME = "https://aiphad0c.github.io/AIphaD0ctrine/"
ARTIST_ID = HOME + "#artist"
REPOSITORY = "https://github.com/AIphaD0c/AIphaD0ctrine"
# Exact public profile hosts and path shapes, never album/track/listener links.
PROFILE_RULES = {
    "soundcloud": ("soundcloud.com", r"/[A-Za-z0-9_-]+/?"),
    "youtube": ("youtube.com", r"/@[A-Za-z0-9_.-]+/?"),
    "instagram": ("www.instagram.com", r"/[A-Za-z0-9_.]+/?"),
    "spotify": ("open.spotify.com", r"/artist/[A-Za-z0-9]{22}/?"),
    "apple_music": ("music.apple.com", r"/[a-z]{2}/artist/[A-Za-z0-9_-]+/[0-9]+/?"),
}
EVIDENCE_STATES = {"registered_in_source", "carbon_attested", "independently_verified"}
FIELDS = {"artist", "canonical_url", "artist_id", "repository", "profiles",
          "profile_evidence", "c1_monitored_profiles"}
SCRIPT_RE = re.compile(
    r'<script\s+type="application/ld\+json"\s*>(.*?)</script>', re.DOTALL
)


def public_profile_url(platform, value):
    if platform not in PROFILE_RULES or not isinstance(value, str):
        return False
    host, pattern = PROFILE_RULES[platform]
    if any(ord(c) < 33 or ord(c) > 126 for c in value) or "\\" in value:
        return False
    try:
        parts = urlsplit(value)
        return (parts.scheme == "https" and parts.netloc == host
                and not parts.query and not parts.fragment
                and "?" not in value and "#" not in value
                and re.fullmatch(pattern, parts.path) is not None)
    except ValueError:
        return False


def registry_errors(data):
    errors = []
    if not isinstance(data, dict) or set(data) != FIELDS:
        return ["G1: unexpected or missing identity registry fields"]
    for field, expected in (("artist", ARTIST), ("canonical_url", HOME),
                            ("artist_id", ARTIST_ID), ("repository", REPOSITORY)):
        if data.get(field) != expected:
            errors.append(f"G1: invalid canonical {field}")
    profiles, evidence = data["profiles"], data["profile_evidence"]
    if not isinstance(profiles, dict) or not isinstance(evidence, dict):
        return errors + ["G1: profiles and evidence must be mappings"]
    if set(profiles) != set(evidence):
        errors.append("G1: each registered profile requires matching provenance")
    seen = set()
    for platform, url in profiles.items():
        if not public_profile_url(platform, url):
            errors.append(f"G1: invalid public artist profile for {platform}")
        elif url.rstrip("/") in seen:
            errors.append("G1: duplicate profile URL")
        else:
            seen.add(url.rstrip("/"))
        entry = evidence.get(platform)
        if not isinstance(entry, dict) or set(entry) != {"status", "observed_on", "source"}:
            errors.append(f"G1: missing typed evidence for {platform}")
            continue
        if (not isinstance(entry["status"], str) or entry["status"] not in EVIDENCE_STATES
                or not isinstance(entry["source"], str) or not entry["source"].strip()):
            errors.append(f"G1: insufficient profile evidence for {platform}")
        try:
            if date.fromisoformat(entry["observed_on"]).isoformat() != entry["observed_on"]:
                raise ValueError()
        except (TypeError, ValueError):
            errors.append(f"G1: invalid evidence date for {platform}")
    # Deliberately pinned in G1; a later review may expand C1 probe scope.
    if data["c1_monitored_profiles"] != ["soundcloud", "youtube"]:
        errors.append("G1: C1 artist monitoring scope changed")
    if not {"soundcloud", "youtube"}.issubset(profiles):
        errors.append("G1: existing monitored profiles missing")
    return errors


def single_jsonld(path):
    scripts = SCRIPT_RE.findall(path.read_text(encoding="utf-8"))
    if len(scripts) != 1:
        raise ValueError("expected exactly one JSON-LD block")
    value = json.loads(scripts[0])
    if not isinstance(value, dict):
        raise ValueError("JSON-LD must be an object")
    return value


def rendered_errors(built, profiles, signals):
    errors = []
    try:
        home = single_jsonld(built / "index.html")
        expected = {"@context": "https://schema.org", "@type": "MusicGroup",
                    "@id": ARTIST_ID, "name": ARTIST, "url": HOME, "genre": "Rock"}
        same = home.pop("sameAs", None)
        if home != expected:
            errors.append("G1: home artist identity fields mismatch")
        if (not isinstance(same, list) or any(not isinstance(u, str) for u in same)
                or len(same) != len(profiles) or set(same) != set(profiles.values())):
            errors.append("G1: home sameAs differs from registered profiles")
    except (OSError, ValueError) as exc:
        errors.append(f"G1: home artist JSON-LD invalid: {exc}")
    expected_artist = {"@id": ARTIST_ID, "@type": "MusicGroup", "name": ARTIST}
    for signal in signals:
        slug = signal["slug"]
        try:
            record = single_jsonld(built / "signals" / slug / "index.html")
            if record.get("@type") != "MusicRecording" or record.get("byArtist") != expected_artist:
                errors.append(f"G1: {slug}: artist reference mismatch")
        except (OSError, ValueError) as exc:
            errors.append(f"G1: {slug}: JSON-LD invalid: {exc}")
    return errors


def validate_identity(root: Path, built: Path | None, signals: list[dict]) -> list[str]:
    try:
        data = yaml.safe_load((root / "_data" / "artist_platforms.yml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return [f"G1: cannot read artist registry: {exc}"]
    errors = registry_errors(data)
    if built is not None and not errors:
        errors.extend(rendered_errors(built, data["profiles"], signals))
    return errors
