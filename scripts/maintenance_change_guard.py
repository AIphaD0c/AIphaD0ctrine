#!/usr/bin/env python3
"""C4.3 structural preview guard for future, separately authorized link changes.

This module never writes files, verifies track identity, or authorizes execution.
No generic patch or arbitrary path is accepted.
"""
import hashlib
import re
from pathlib import Path
from urllib.parse import urlsplit

FIELDS = {"soundcloud_url": "soundcloud", "spotify_url": "spotify",
          "apple_music_url": "apple_music"}
PATH = re.compile(r"_signals/([a-z0-9]+(?:-[a-z0-9]+)*)\.md\Z")
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
FRONT = re.compile(rb"\A---\n(.*?)\n---\n", re.DOTALL)
MAX_FILE = 256_000


class PreviewDenied(ValueError):
    pass


def strict_destination(field, value):
    if field not in FIELDS or not isinstance(value, str) or not 1 <= len(value) <= 400:
        return False
    if not re.fullmatch(r"https://[A-Za-z0-9./_?=&%-]+", value):
        return False
    try:
        p = urlsplit(value)
        if p.scheme != "https" or p.fragment or p.username or p.password or p.port is not None:
            return False
        if field == "soundcloud_url":
            return (p.netloc == "soundcloud.com" and not p.query
                    and bool(re.fullmatch(r"/aipha-d0c/[a-z0-9]+(?:-[a-z0-9]+)*", p.path))
                    and p.path != "/aipha-d0c/sets")
        if field == "spotify_url":
            return (p.netloc == "open.spotify.com" and not p.query
                    and bool(re.fullmatch(r"/track/[A-Za-z0-9]{22}", p.path)))
        if field == "apple_music_url":
            if p.netloc != "music.apple.com":
                return False
            if re.fullmatch(r"/[a-z]{2}/song/(?:[A-Za-z0-9%-]+/)?[0-9]+", p.path):
                return not p.query
            return bool(re.fullmatch(r"/[a-z]{2}/album/(?:[A-Za-z0-9%-]+/)?[0-9]+", p.path)
                        and re.fullmatch(r"i=[0-9]+", p.query))
    except ValueError:
        return False
    return False


def preview(root, operation, decision):
    """Return a hypothetical byte-preserving preview, never write it.

    A decision is not authority. This is a structural policy only: identity,
    reachable destination and human approval must still be verified independently.
    Restrict edits to flat scalar front matter, rejecting ambiguous YAML.
    """
    if not isinstance(operation, dict) or set(operation) != {"path", "field", "base_sha256", "new_url"}:
        raise PreviewDenied("invalid_operation")
    if not isinstance(decision, dict) or decision.get("decision") != "metadata_review" \
            or decision.get("execution_authorized") is not False:
        raise PreviewDenied("metadata_review_required")
    path, field, digest, url = (operation[k] for k in ("path", "field", "base_sha256", "new_url"))
    match = PATH.fullmatch(path) if isinstance(path, str) else None
    if not match or not isinstance(field, str) or field not in FIELDS:
        raise PreviewDenied("path_or_field_denied")
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest) or not strict_destination(field, url):
        raise PreviewDenied("invalid_digest_or_destination")
    root = Path(root).resolve()
    directory = root / "_signals"
    target = root / path
    if directory.is_symlink() or target.is_symlink() or not target.is_file() \
            or target.resolve().parent != directory:
        raise PreviewDenied("not_existing_regular_catalog_file")
    if target.stat().st_size > MAX_FILE:
        raise PreviewDenied("file_too_large")
    original = target.read_bytes()
    if hashlib.sha256(original).hexdigest() != digest:
        raise PreviewDenied("base_content_changed")
    front = FRONT.match(original)
    if not front:
        raise PreviewDenied("unsupported_front_matter")
    header = front.group(1).split(b"\n")
    fields = {}
    # Flat, single-line scalar subset; reject duplicate keys, aliases, flow
    # structures, multiline scalars, comments and ambiguous YAML syntax.
    scalar = re.compile(rb"""(?:[0-9]+|[A-Za-z0-9_/-]+|"[^"\\\r\n]*"|'[^'\r\n]*')\Z""")
    for idx, line in enumerate(header):
        entry = re.fullmatch(rb"([a-z_][a-z0-9_]*): (.*)", line)
        if not entry or not scalar.fullmatch(entry.group(2)) or entry.group(1) in fields:
            raise PreviewDenied("ambiguous_front_matter")
        fields[entry.group(1)] = idx
    if not {b"title", b"vial", b"order", b"layout", b"lyrics_status"} <= fields.keys():
        raise PreviewDenied("missing_canonical_metadata")
    key = field.encode("ascii")
    replacement = key + b': "' + url.encode("ascii") + b'"'
    if decision.get("action") == "review_metadata":
        if decision.get("finding_id") != "c1.unregistered" or key in fields:
            raise PreviewDenied("only_unregistered_field_may_be_added")
        header.append(replacement)
    elif decision.get("action") == "verify_replacement":
        if decision.get("finding_id") != "c1.missing.signal:" + match.group(1) + ":" + FIELDS[field] or key not in fields:
            raise PreviewDenied("replacement_not_bound_to_confirmed_link")
        if header[fields[key]] == replacement:
            raise PreviewDenied("no_change")
        header[fields[key]] = replacement
    else:
        raise PreviewDenied("action_denied")
    candidate = b"---\n" + b"\n".join(header) + b"\n---\n" + original[front.end():]
    return {"candidate_bytes": candidate, "candidate_sha256": hashlib.sha256(candidate).hexdigest(),
            "base_sha256": digest, "path": path, "field": field,
            "state": "structural_preview_only", "identity_verified": False,
            "execution_authorized": False}
