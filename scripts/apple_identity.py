"""Bind Apple catalogue evidence to the reviewed public artist profile."""
from pathlib import Path

import yaml

from validate_artist_identity import ARTIST, public_profile_url

APPLE_ARTIST_ID = 6777230412


def matches_apple_artist(value) -> bool:
    return type(value) is int and value == APPLE_ARTIST_ID


def load_apple_registry(root: Path) -> dict | None:
    """Read the registry once and return it only with an attested Apple ID."""
    try:
        path = root / "_data" / "artist_platforms.yml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        url = data["profiles"]["apple_music"]
        status = data["profile_evidence"]["apple_music"]["status"]
        if (data["artist"] == ARTIST and public_profile_url("apple_music", url)
                and url.rstrip("/").endswith(f"/{APPLE_ARTIST_ID}")
                and status in ("carbon_attested", "independently_verified")):
            return data
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError):
        return None
    return None


def validate_apple_registry(root: Path) -> bool:
    return load_apple_registry(root) is not None
