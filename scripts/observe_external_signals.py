#!/usr/bin/env python3
"""C3: external discovery observations, not proof of independent endorsement."""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError

import yaml
from apple_identity import load_apple_registry, matches_apple_artist
from collect_maintenance_evidence import unique_fields
from validate_catalog import FM_RE, OPTIONAL_LINKS, source_catalog
from brave_efficiency import (ENDPOINT, RESULT_COUNT, request_params, deduplicated_plan,
                              pause_reason, execution_record, last_complete_observation)
import brave_budget
import brave_monitoring
import brave_resilience

ARTIST = "AIphaD0c"
PROJECT = "AIphaD0ctrine"
UA = "AIphaD0ctrine-C3/1.0 (https://github.com/AIphaD0c/AIphaD0ctrine)"
TRACKING = {"si", "fbclid", "gclid", "igshid"}
MAX_BODY = 4_000_000
APPLE_SEARCH = "https://itunes.apple.com/search"
BRAVE_TRACK_BATCH = 17
BRAVE_LANGUAGE_BATCH = 5
BRAVE_RESULT_COUNT = RESULT_COUNT
BRAVE_LANGUAGES = ("fi", "de", "es", "fr", "pt-br", "it", "sv", "nl", "pl",
                   "jp", "ko", "zh-hans", "hi", "ar", "tr")


def norm(value):
    return "".join(c for c in unicodedata.normalize("NFKC", str(value)).casefold()
                   .replace("@", "a") if c.isalnum())


def has_artist(text):
    # Avoid matching a partial artist name inside a different word.
    return bool(re.search(r"(?<![a-z0-9])(?:aipha[\s_-]*d0ctrine|aipha[\s_-]*d0c)(?![a-z0-9])",
                          str(text), re.I))


def canonical_url(value):
    try:
        p = urlsplit(value)
        if p.scheme != "https" or not p.hostname or p.username or p.password:
            return None
        if p.port not in (None, 443):
            return None
        pairs = parse_qsl(p.query, keep_blank_values=True, max_num_fields=50)
        if any(k.lower() in {"token", "key", "api_key", "signature", "auth", "access_token",
                            "secret", "password"} for k, _ in pairs):
            return None
        query = urlencode(sorted((k, v) for k, v in pairs
                                 if not k.lower().startswith("utm_") and k.lower() not in TRACKING))
        return urlunsplit(("https", p.hostname.lower(), p.path.rstrip("/") or "/", query, ""))
    except (ValueError, TypeError):
        return None


def catalog(root):
    platforms = load_apple_registry(root)
    if platforms is None:
        raise ValueError("Missing or invalid Apple artist identity in the registry")
    vials, signals, errors = source_catalog(root)
    if errors:
        raise ValueError("; ".join(errors))
    own = set()
    for url in platforms["profiles"].values():
        own.add(canonical_url(url))
    repository = platforms.get("repository")
    if repository:
        own.add(canonical_url(repository))
    # These four named links are maintained by Carbon in the canonical PETA_FAB page.
    # Do not classify arbitrary links in lyrics or external search text as owned.
    peta = root / "peta-fab.md"
    if peta.is_file():
        for label, url in re.findall(r"\[([^\]\n]+)\]\((https://[^\s)]+)\)",
                                     peta.read_text(encoding="utf-8")):
            if label in {"Watch the full PETA_FAB concert film", "Watch t&lt;0",
                         "YouTube playlist", "Listen to PETA_FAB"}:
                key = owned_resource_key(canonical_url(url))
                if key and key[0] in {"youtube_video", "youtube_playlist", "apple_album"}:
                    own.add(canonical_url(url))
    for vial in vials:
        own.add(canonical_url(vial["soundcloud_url"]))
    rows = {}
    for song in signals:
        raw = (root / "_signals" / (song["slug"] + ".md")).read_text(encoding="utf-8")
        meta = yaml.safe_load(FM_RE.match(raw).group(1))
        links = [canonical_url(meta[k]) for k in OPTIONAL_LINKS if meta.get(k)]
        own.update(links)
        # Scheduled IDs remain excluded until reviewed public-release evidence
        # is available (G4); this does not assert playback of registered videos.
        video_id = meta.get("youtube_video_id")
        if (not meta.get("youtube_publish_at") and isinstance(video_id, str)
                and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id)):
            own.add("https://www.youtube.com/watch?v=" + video_id)
        rows[song["slug"]] = {"title": song["title"], "vial": song["vial"],
                              "registered_release_links": links}
    # G4 adds only source-validated, reviewed public watch records.
    from validate_video_catalog import collect_records, UTC
    records, _, problems = collect_records(root, datetime.now(UTC))
    if problems:
        raise ValueError("; ".join(problems))
    for record in records.values():
        own.add(canonical_url("https://www.youtube.com/watch?v=" + record["video_id"]))
    return rows, own - {None}


class NoBraveRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get_json(base, params, headers=None):
    req = Request(base + "?" + urlencode(params),
                  headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})})
    open_request = build_opener(NoBraveRedirect()).open if base == ENDPOINT else urlopen
    with open_request(req, timeout=18) as response:
        body = response.read(MAX_BODY + 1)
    if len(body) > MAX_BODY:
        raise ValueError("response exceeds size limit")
    data = json.loads(body, object_pairs_hook=unique_fields if base == APPLE_SEARCH else None)
    if not isinstance(data, dict):
        raise ValueError("unexpected response shape")
    return data


def title_key(value):
    """Keep title operators significant and retain the HE@T / Heat match."""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value).casefold().replace("@", "a")
    return re.sub(r"\s*([=→<])\s*", r"\1", " ".join(text.split()))


def matches(title, rows):
    key = title_key(title)
    hits = [slug for slug, row in rows.items() if key and key == title_key(row["title"])]
    return hits if len(hits) == 1 else []


# Reviewed non-VIAL Apple recordings (H6). Keep their evidence outside the
# canonical signal list consumed by C4.4. Never load the H6 patch map at runtime.
PETA_ALBUM = 6818471812
WIESN_ALBUM = 6809757265
APPLE_VARIANTS = {
    6818471815: (PETA_ALBUM, "peta_fab:t-before-zero", "t<0"),
    6818472057: (PETA_ALBUM, "peta_fab:t-0", "t=0"),
    6818472059: (PETA_ALBUM, "peta_fab:sugar-cane", "Sugar Cane"),
    6818472060: (PETA_ALBUM, "peta_fab:heat-without-heirs", "Heat Without Heirs"),
    6818472061: (PETA_ALBUM, "peta_fab:t-to-0", "T → 0"),
    6818472062: (PETA_ALBUM, "peta_fab:vestigial-mind", "Vestigial Mind"),
    6818472063: (PETA_ALBUM, "peta_fab:cxc", "CxC"),
    6818472064: (PETA_ALBUM, "peta_fab:wasted-time", "Waisted Time"),
    6818472065: (PETA_ALBUM, "peta_fab:end-trophy-optimized-obligated", "End Trophy"),
    6809757266: (WIESN_ALBUM, "variant:cxc-auf-die-wiesn", "CxC Auf die Wiesn"),
}
VERSION_TITLES = {title_key(title) for _, _, title in APPLE_VARIANTS.values()}


def apple_ids(url, country=None):
    """Return (track, album) for a song URL or an album URL with exactly one i."""
    if not isinstance(url, str) or len(url) > 1024:
        return None
    try:
        p = urlsplit(url)
        pairs = parse_qsl(p.query, keep_blank_values=True, max_num_fields=16)
    except ValueError:
        return None
    path = re.fullmatch(r"/(fi|us)/(song|album)/(?:[^/]+/)?([1-9][0-9]{0,18})/?", p.path)
    if (p.scheme != "https" or p.netloc != "music.apple.com" or p.fragment or not path
            or (country and country != path[1])):
        return None
    ids = [v for k, v in pairs if k == "i"]
    if path[2] == "song":
        return (int(path[3]), None) if not ids else None
    if len(ids) != 1 or not re.fullmatch(r"[1-9][0-9]{0,18}", ids[0]):
        return None
    return int(ids[0]), int(path[3])


def registered_tracks(rows):
    by_id = {}
    for slug, row in rows.items():
        for link in row.get("registered_release_links", []):
            ids = apple_ids(link)
            if ids:
                by_id.setdefault(ids[0], set()).add((slug, ids[1]))
    return by_id


def apple_recording(item, country, rows, registered):
    """Resolve one edition or abstain. A conflicting ID cannot fall back to a title."""
    ids = apple_ids(item.get("trackViewUrl"), country)
    if not ids:
        return None
    tid, album = ids
    if "trackId" in item and (type(item["trackId"]) is not int or item["trackId"] != tid):
        return None
    if "collectionId" in item:
        collection = item["collectionId"]
        if type(collection) is not int or collection <= 0 or (album and collection != album):
            return None
        album = collection
    title = title_key(item["trackName"])
    owners = registered.get(tid, set())
    if tid in APPLE_VARIANTS:
        expected_album, key, expected_title = APPLE_VARIANTS[tid]
        if owners or (album and album != expected_album) or title != title_key(expected_title):
            return None
        return tid, "catalog_variant", [], key
    if album in {PETA_ALBUM, WIESN_ALBUM}:
        return None
    if owners:
        if len(owners) != 1:
            return None
        (slug, expected_album), = owners
        if expected_album and album and expected_album != album:
            return None
        # The attested distribution alias belongs to this Apple recording only.
        alias = (tid == 6784344573 and slug == "aiphad0c" and title == "dummy matter")
        if not alias and title != title_key(rows[slug]["title"]):
            return None
    else:
        # Preserve discovery of new releases. A shared version title alone
        # cannot establish which recording was observed.
        hits = matches(title, rows)
        if not hits or title in VERSION_TITLES or tid == 6784344573:
            return None
        slug, = hits
    return tid, "catalog_discovery", [slug], "signal:" + slug


def evidence(url, provider, kind, slugs=(), source_date=None, target=None):
    url = canonical_url(url)
    if not url:
        return None
    return {"url": url, "provider": provider, "kind": kind, "signals": sorted(set(slugs)),
            "source_date": source_date if isinstance(source_date, str) else None,
            "query_target": target}


def apple(rows, country):
    data = get_json(APPLE_SEARCH,
                    {"term": ARTIST, "entity": "song", "country": country, "limit": 200})
    if not isinstance(data.get("results"), list):
        raise ValueError("missing results")
    results = []
    registered = registered_tracks(rows)
    for item in data["results"]:
        if (not isinstance(item, dict) or not matches_apple_artist(item.get("artistId"))
                or item.get("kind", "song") != "song" or item.get("wrapperType", "track") != "track"
                or not isinstance(item.get("artistName"), str) or norm(item["artistName"]) != norm(ARTIST)
                or not isinstance(item.get("trackName"), str)):
            continue
        resolved = apple_recording(item, country, rows, registered)
        if resolved:
            tid, kind, slugs, key = resolved
            entry = evidence(item.get("trackViewUrl"), "apple-" + country,
                             kind, slugs, item.get("releaseDate"))
            if entry is not None:
                entry["apple_artist_id"] = item["artistId"]
                entry["apple_track_id"] = tid
                entry["recording_key"] = key
                results.append(entry)
    return results


def musicbrainz(rows):
    data = get_json("https://musicbrainz.org/ws/2/recording/",
                    {"query": 'artist:"' + ARTIST + '"', "fmt": "json", "limit": 100})
    if not isinstance(data.get("recordings"), list):
        raise ValueError("missing recordings")
    results = []
    for item in data["recordings"]:
        names = [entry.get("name", "") for entry in item.get("artist-credit", [])
                 if isinstance(entry, dict)]
        if not any(norm(name) == norm(ARTIST) for name in names):
            continue
        # No cross-provider recording ID exists for these shared titles.
        if title_key(item.get("title")) in VERSION_TITLES:
            continue
        slugs = matches(item.get("title", ""), rows)
        identifier = item.get("id", "")
        if slugs and re.fullmatch(r"[a-f0-9-]{36}", identifier):
            results.append(evidence("https://musicbrainz.org/recording/" + identifier,
                                    "musicbrainz", "catalog_discovery", slugs,
                                    item.get("first-release-date")))
    return results


def owned_resource_key(url):
    """Match only resource-equivalent URLs; never infer ownership from a name."""
    if not url:
        return None
    p = urlsplit(url)
    host, path = p.hostname, p.path.rstrip("/")
    q = dict(parse_qsl(p.query))
    video = None
    if host == "youtu.be":
        video = path.removeprefix("/")
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        if path == "/watch":
            video = q.get("v")
        elif path.startswith(("/shorts/", "/live/", "/embed/")):
            video = path.split("/", 2)[2]
        elif path == "/playlist" and re.fullmatch(r"[A-Za-z0-9_-]+", q.get("list", "")):
            return ("youtube_playlist", q["list"])
    if video and re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
        return ("youtube_video", video)
    if host == "music.apple.com":
        m = re.fullmatch(r"/[a-z]{2}/(artist|album)/[^/]+/([0-9]+)", path)
        if m and not q:  # an album URL with ?i= is a distinct track
            return ("apple_" + m[1], m[2])
    if host in {"instagram.com", "www.instagram.com"}:
        m = re.fullmatch(r"/([A-Za-z0-9_.]+)(?:/(?:reels|tagged))?", path)
        if m and not q and m[1].casefold() not in {"p", "reel", "explore", "stories", "accounts"}:
            return ("instagram_profile", m[1].casefold())
    return ("url", url)


def is_owned_url(url, own):
    if url in own:
        return True
    key = owned_resource_key(url)
    return key is not None and any(key == owned_resource_key(item) for item in own)


def classify_web(url, title, description, own):
    url = canonical_url(url)
    if not url:
        return None
    p = urlsplit(url)
    host, path = p.hostname, p.path.casefold()
    text = title + " " + description
    if not has_artist(text):
        return None
    if (is_owned_url(url, own) or host == "aiphad0c.github.io"
            or (host == "github.com" and path.startswith("/aiphad0c/"))
            or (host in {"soundcloud.com", "www.soundcloud.com"} and
                (path == "/aipha-d0c" or path.startswith("/aipha-d0c/")))
            or (host in {"youtube.com", "www.youtube.com"} and
                (path == "/@aiphad0c" or path.startswith("/@aiphad0c/")))):
        return "owned_discovery"
    if re.search(r"\b(?:paid promotion|buy (?:streams|followers|plays)|music promotion services|"
                 r"guaranteed (?:streams|plays)|sponsored placement|submit your music)\b",
                 text, re.I):
        return None
    if host in {"open.spotify.com", "music.apple.com", "soundcloud.com", "www.soundcloud.com",
                "youtube.com", "www.youtube.com", "youtu.be", "music.youtube.com",
                "shazam.com", "www.shazam.com", "musicbrainz.org", "deezer.com",
                "www.deezer.com", "tidal.com", "listen.tidal.com", "bandcamp.com",
                "instagram.com", "www.instagram.com"}:
        if "/playlist/" in path or "/sets/" in path or path == "/playlist":
            return "playlist_candidate"
        return "platform_discovery"
    # Unknown ownership, paid status and context must be manually verified.
    return "independent_candidate"


def brave(query, target, rows, own, key, language="en"):
    data = get_json(ENDPOINT, request_params(query, language),
                    {"X-Subscription-Token": key})
    web = data.get("web", {})
    if not isinstance(web, dict) or not isinstance(web.get("results", []), list):
        raise ValueError("unexpected search response")
    results = []
    for item in web.get("results", []):
        title = str(item.get("title") or "")
        description = str(item.get("description") or "")
        kind = classify_web(item.get("url"), title, description, own)
        if kind:
            # Search query alone is not evidence that a specific track appears.
            slugs = []
            if target in rows:
                # Match complete title as a phrase, not as a substring.
                phrase = re.escape(rows[target]["title"])
                if re.search(r"(?<!\w)" + phrase + r"(?!\w)", title + " " + description, re.I):
                    slugs = [target]
            results.append(evidence(item.get("url"), "brave", kind, slugs,
                                    item.get("page_age"), target))
    return results


def query_plan(rows, now, budgeted=False):
    """Stable plan; budgeted prefix rotates tracks and prioritizes VIAL.6."""
    keys = sorted(rows)
    day = now.date().toordinal()
    start = (day if budgeted else day * BRAVE_TRACK_BATCH) % max(1, len(keys))
    ordered = keys[start:] + keys[:start]
    if budgeted and now.date().isoformat() in {
            "2026-12-18", "2026-12-19", "2026-12-20", "2026-12-21",
            "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25"}:
        priority = [k for k in keys if rows[k].get("vial") == 6]
        if priority and now.date().isoformat() != "2026-12-18":
            pivot = day % len(priority)
            priority = priority[pivot:] + priority[:pivot]
        ordered = priority + [k for k in ordered if k not in priority]
    selected = ordered[:min(BRAVE_TRACK_BATCH, len(keys))]
    plan = [(ARTIST, '"' + ARTIST + '"', "en"),
            (PROJECT, '"' + PROJECT + '"', "en"),
            ("PETA_FAB", '"' + ARTIST + '" "PETA_FAB"', "en")]
    plan += [(slug, '"' + ARTIST + '" "' + rows[slug]["title"].replace('"', '') + '"', "en")
             for slug in selected]
    lang_start = (day * BRAVE_LANGUAGE_BATCH) % len(BRAVE_LANGUAGES)
    plan += [("artist-project", '"' + ARTIST + '" OR "' + PROJECT + '"',
              BRAVE_LANGUAGES[(lang_start + i) % len(BRAVE_LANGUAGES)])
             for i in range(BRAVE_LANGUAGE_BATCH)]
    return plan


BRAVE_ERROR_CODES = {"VALIDATION", "SUBSCRIPTION_TOKEN_INVALID",
                     "SUBSCRIPTION_TOKEN_INACTIVE", "SUBSCRIPTION_TOKEN_DEACTIVATED",
                     "QUOTA_LIMITED", "RATE_LIMITED", "INTERNAL",
                     "SUBSCRIPTION_TOKEN_MISSING"}


def safe_http_diagnostic(exc, provider):
    result = {"http_status": exc.code}
    if provider == "brave":
        try:
            payload = json.loads(exc.read(16384))
            code = payload.get("error", {}).get("code")
            if isinstance(code, str) and code in BRAVE_ERROR_CODES:
                result["api_error_code"] = code
        except (OSError, ValueError, AttributeError, TypeError):
            pass
    return result


def collect(rows, own, now, key=None, offline=False, event=None, permit=None, clock=None):
    """I3: catalogues remain independent; only a verified permit allows Brave."""
    coverage, observations = [], []
    brave_observations = []
    clock = clock or (lambda: datetime.now(timezone.utc))
    if offline or event not in {"schedule", "workflow_dispatch"}:
        permit = None
    if permit is not None and not isinstance(permit, brave_budget.Permit):
        raise ValueError("invalid budget permit")

    def run(name, target, fn, language=None):
        entry = {"provider": name, "target": target}
        if language:
            entry.update(country="ALL", search_lang=language)
        if offline:
            coverage.append({**entry, "status": "offline"})
            return
        try:
            values = [v for v in fn() if v is not None]
            if name == "brave":
                # Search results are transient; no individual Brave data in artifacts.
                brave_observations.extend(values)
                coverage.append({**entry, "status": "ok"})
            else:
                observations.extend(values)
                coverage.append({**entry, "status": "ok", "matched": len(values)})
        except HTTPError as exc:
            coverage.append({**entry, "status": "unavailable",
                             "error_type": "HTTPError", **safe_http_diagnostic(exc, name)})
        except Exception as exc:
            coverage.append({**entry, "status": "unavailable",
                             "error_type": type(exc).__name__})

    for country in ("fi", "us"):
        run("apple-" + country, ARTIST, lambda country=country: apple(rows, country))
    run("musicbrainz", ARTIST, lambda: musicbrainz(rows))
    stopped, eligible_index, last_start = False, 0, None
    plan = list(deduplicated_plan(query_plan(rows, now, budgeted=permit is not None)))
    release_valid = True
    if permit is not None and now.date() == brave_budget.RELEASE_AT.date():
        vial6 = {k for k, row in rows.items() if row.get("vial") == 6}
        release_valid = (len(vial6) == 8 and len(plan) >= 11
                         and {r[0] for r in plan[3:11]} == vial6
                         and not any(r[3] for r in plan[:11]))
    for target, query, language, duplicate in plan:
        entry = {"provider": "brave", "target": target, "country": "ALL",
                 "search_lang": language, "status": "offline" if offline else "skipped_policy"}
        if offline:
            coverage.append(entry)
            continue
        entry["duplicate"] = duplicate
        if permit is None:
            entry["skip_reason"] = pause_reason(event)
        elif duplicate:
            entry["skip_reason"] = "duplicate_query"
        else:
            eligible_index += 1
            if eligible_index > permit.limit:
                entry["skip_reason"] = "reserved_limit"
            elif not release_valid:
                entry["skip_reason"] = "release_catalog_mismatch"
            elif not key:
                entry["status"] = "not_configured"
            elif stopped:
                entry["skip_reason"] = "provider_stop"
            else:
                if last_start is not None:
                    time.sleep(max(0.0, 1.0-(time.monotonic()-last_start)))
                # Debit before invocation; never retry or refund, even on failure.
                if permit.take(clock()):
                    last_start = time.monotonic()
                    run("brave", target, lambda: brave(query, target, rows, own, key, language), language)
                    coverage[-1]["duplicate"] = False
                    stopped = coverage[-1]["status"] != "ok"
                    continue
                entry["skip_reason"] = "reservation_expired"
        coverage.append(entry)
    # Retain only aggregate, non-reconstructable operational counts from Brave.
    # No URL, snippet, date, track attribution or hash of a result is persisted.
    return coverage, observations + brave_observations


def merge_observations(values, previous, stamp):
    old = {r["url"]: r for r in previous if isinstance(r, dict) and
           isinstance(r.get("url"), str) and isinstance(r.get("first_seen"), str)}
    fresh = {}
    for v in values:
        url = v["url"]
        if url not in fresh:
            fresh[url] = {"url": url, "first_seen": old.get(url, {}).get("first_seen", stamp),
                          "last_seen": stamp, "evidence": [], "new": url not in old}
        if v not in fresh[url]["evidence"]:
            fresh[url]["evidence"].append(v)
    # Keep a rolling baseline even when a search is skipped or temporarily unavailable.
    ledger = {**old, **{u: {"url": u, "first_seen": x["first_seen"], "last_seen": stamp}
                        for u, x in fresh.items()}}
    ledger = sorted(ledger.values(), key=lambda x: (x.get("last_seen", ""), x["url"]),
                    reverse=True)[:5000]
    return sorted(fresh.values(), key=lambda x: x["url"]), ledger


def reconcile_apple(values):
    """Withhold conflicting recording assignments even across storefronts."""
    keys = {}
    for entry in values:
        if "apple_track_id" in entry:
            keys.setdefault(entry["apple_track_id"], set()).add(entry["recording_key"])
    conflicts = {tid for tid, names in keys.items() if len(names) > 1}
    return [e for e in values if e.get("apple_track_id") not in conflicts], len(conflicts)


def report(rows, coverage, observations, previous, now, previous_report=None, permit=None):
    stamp = now.isoformat(timespec="seconds")
    brave_values = [e for e in observations if e["provider"] == "brave"]
    catalog_values = [e for e in observations if e["provider"] != "brave"]
    catalog_values, conflicts = reconcile_apple(catalog_values)
    brave_urls = {e["url"] for e in brave_values}
    brave_candidates = {e["url"] for e in brave_values if e["kind"].endswith("_candidate")}
    # Only aggregate counts, never Brave URLs/snippets or historical identities.
    # Categories may overlap if the same URL is classified differently in a run.
    by_kind = {kind: len({e["url"] for e in brave_values if e["kind"] == kind})
               for kind in ("owned_discovery", "platform_discovery",
                            "independent_candidate", "playlist_candidate")}
    current, ledger = merge_observations(catalog_values, previous, stamp)
    for slug, row in rows.items():
        relevant = [e for x in current for e in x["evidence"] if slug in e["signals"]]
        row["publication"] = "registered_link" if row["registered_release_links"] else "not_registered"
        row["discovery"] = ("observed" if any(e["kind"] in {"catalog_discovery",
                            "platform_discovery", "owned_discovery"} for e in relevant)
                            else "not_observed_this_run")
        row["independent_detection"] = ("candidate_requires_review" if any(e["kind"] in {
            "independent_candidate", "playlist_candidate"} for e in relevant)
            else "not_verified")
    result = {"schema_version": 2, "checked_at_utc": stamp, "coverage": coverage,
            "apple_conflicting_track_ids": conflicts,
            "brave_summary": {"unique_matched_urls": len(brave_urls),
                              "candidate_urls": len(brave_candidates),
                              "individual_results_retained": False,
                              "class_counts": by_kind},
            "signals": rows, "observations": current, "ledger": ledger,
            "limitations": ["Search results are not proof of actual indexing or listening.",
                            "Candidates are not verified organic mentions.",
                            "Absent results and unavailable sources do not imply absence.",
                            "Brave observations are transient; aggregate counts only, no historical Brave URL ledger."]}
    planned = [r for r in coverage if r["provider"] == "brave"]
    if permit is not None:
        duplicates = sum(r.get("duplicate") is True for r in planned)
        result["brave_execution"] = execution_record({
            "state": "budgeted", "reason": "authorized_slot", "planned": len(planned),
            "unique_planned": len(planned)-duplicates, "duplicates": duplicates,
            "reserved": permit.limit, "attempts": permit.attempts}, len(planned))
        if permit.attempts != sum(r["status"] in {"ok", "unavailable"} for r in planned):
            raise ValueError("attempt evidence disagrees with permit")
        result["last_brave_observation"] = last_complete_observation(previous_report, now)
        result["brave_budget"] = {
            k: permit.reservation[k] for k in ("period", "day", "run_id", "reserved",
                "prior_reserved", "allocated", "monthly_ceiling", "baseline_attempts", "additional_ceiling",
                "grant_sha256")}
        result["brave_budget"]["state"] = "reserved"
        result["limitations"].append("Reserved capacity is conservatively debited, not provider billing.")
    elif planned and all(r["status"] == "skipped_policy" for r in planned):
        if brave_values:
            raise ValueError("Brave results in a policy-paused run")
        duplicates = sum(r["duplicate"] for r in planned)
        result["brave_execution"] = execution_record({
            "state": "skipped_policy", "reason": planned[0]["skip_reason"],
            "planned": len(planned), "unique_planned": len(planned) - duplicates,
            "duplicates": duplicates, "attempts": 0}, len(planned))
        result["last_brave_observation"] = last_complete_observation(previous_report, now)
        result["limitations"].append("Brave was not queried; current discovery counts are unmeasured.")
    return result


def render(result):
    from collections import Counter
    counts = Counter(c["status"] for c in result["coverage"])
    brave_coverage = Counter(c["status"] for c in result["coverage"] if c["provider"] == "brave")
    http_errors = Counter((c["provider"], c["http_status"], c.get("api_error_code", ""))
                          for c in result["coverage"] if "http_status" in c)
    observations = result["observations"]
    lines = ["# C3 — External signal observations", "", result["checked_at_utc"], "",
             f"- Canonical signals: {len(result['signals'])}",
             f"- Source/query coverage: {dict(counts)}",
             f"- Brave query status: {dict(brave_coverage)}",
             *[f"- HTTP error: {provider} {status} {code or '-'} ({count} queries)"
               for (provider, status, code), count in sorted(http_errors.items())],
             f"- Catalog URLs observed: {len(observations)}",
             f"- Conflicting Apple track IDs withheld: {result.get('apple_conflicting_track_ids', 0)}",
             f"- New URLs relative to retained baseline: {sum(x['new'] for x in observations)}",
             ]
    execution = result.get("brave_execution")
    if execution:
        if execution["state"] == "skipped_policy":
            lines.append(f"- Brave: skipped by policy ({execution['reason']}); "
                         f"{execution['planned']} planned, {execution['unique_planned']} unique, 0 attempted. "
                         "Current matches/candidates: not measured.")
        else:
            lines.append(f"- Brave: {execution['reserved']} reserved; {execution['attempts']} attempted; "
                         f"{brave_coverage.get('ok', 0)} successful; {execution['planned']} planned.")
            if brave_coverage.get("ok", 0):
                lines.append(f"- Current budgeted sample: {result['brave_summary']['unique_matched_urls']} matches; "
                             f"{result['brave_summary']['candidate_urls']} unverified candidates.")
            else:
                lines.append("- Current matches/candidates: not measured.")
        last = result.get("last_brave_observation")
        if last:
            lines.append(f"- Last complete Brave observation (historical): {last['checked_at_utc']}; "
                         f"{last['queries_ok']} successful queries; {last['unique_matched_urls']} matches; "
                         f"{last['candidate_urls']} unverified candidates.")
        else:
            lines.append("- Last complete Brave observation: unavailable.")
    else:
        lines += [
             f"- Brave unique matched URLs (this run only): {result['brave_summary']['unique_matched_urls']}",
             f"- Brave independent/playlist candidate URLs (unverified, this run only): {result['brave_summary']['candidate_urls']}",
             "- Brave classified URL counts (this run only; categories may overlap): "
             + ", ".join(f"{k}: {v}" for k, v in
                         result["brave_summary"].get("class_counts", {}).items()),
                 ]
    budget = result.get("brave_budget")
    if budget:
        lines.append("- I3 budget state: " + budget["state"] + "; provider billing unverified.")
    resilience = result.get("brave_resilience")
    if resilience:
        state = resilience["current"]
        lines.append(f"- I5 Brave circuit: {state['state']} ({state['reason']}); "
                     "no automatic retries or recovery.")
        last = resilience.get("last_latch")
        if last:
            lines.append(f"- Last same-grant latch: {last['reason']}; "
                         f"run {last['run_id']}; {last['checked_at_utc']}.")
    lines += [
             "- Verified organic mentions: not automatically determined.", "",
             "No result is not proof of absence. See JSON for coverage and non-Brave catalog evidence.",
             "Brave Search results (including URLs) are not retained or rendered. Search powered by Brave.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("."))
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--output", type=Path, default=Path("c3-report"))
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    rows, own = catalog(args.source)
    previous = []
    previous_report = None
    if args.previous and args.previous.is_file():
        try:
            data = json.loads(args.previous.read_text(encoding="utf-8"))
            previous_report = data
            if isinstance(data.get("ledger"), list):
                if data.get("schema_version") == 2:
                    previous = data["ledger"]
                elif data.get("schema_version") == 1:
                    # Legacy ledger lacks provenance; preserve only URLs independently
                    # evidenced by a non-Brave catalog in the previous report.
                    safe = {x["url"] for x in data.get("observations", [])
                            if any(e.get("provider") in {"apple-fi", "apple-us", "musicbrainz"}
                                   for e in x.get("evidence", []))}
                    previous = [x for x in data["ledger"] if x.get("url") in safe]
        except (OSError, ValueError, AttributeError):
            pass
    now = datetime.now(timezone.utc)
    event = os.getenv("GITHUB_EVENT_NAME")
    permit = None if args.offline else brave_budget.claim(args.source, now=now)
    # No key passed to collect unless a durable reservation has been claimed.
    key = os.getenv("BRAVE_SEARCH_API_KEY") if permit is not None else None
    coverage, observations = collect(rows, own, now, key=key, offline=args.offline,
                                     event=event, permit=permit)
    result = report(rows, coverage, observations, previous, now, previous_report, permit)
    if not args.offline:
        try:
            decision = brave_budget.read_json(args.source/brave_budget.DIR/"decision.json")
            if not isinstance(decision, dict):
                raise ValueError("invalid budget decision")
        except (OSError, ValueError, TypeError, AttributeError):
            decision = {"state": "blocked", "reason": "budget_or_history_unavailable"}
        if permit is None:
            state = "disabled" if decision.get("state") == "disabled" else "blocked"
            result["brave_budget"] = {"state": state, "attempts": 0}
        result["brave_attempt_evidence"] = brave_monitoring.carry_attempts(
            args.source, previous_report, result, now)
        try:
            grant = brave_budget.read_json(args.source/brave_budget.GRANT_PATH)
        except (OSError, ValueError, TypeError, AttributeError):
            grant = None
        try:
            run_id = brave_budget.positive(int(os.getenv("GITHUB_RUN_ID", "")))
        except (ValueError, TypeError):
            run_id = None
        result["brave_resilience"] = brave_resilience.finish(
            result, decision, grant, now, run_id, previous_report)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "observations.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n",
                                                   encoding="utf-8")
    summary = render(result)
    (args.output / "summary.md").write_text(summary, encoding="utf-8")
    print(summary)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(summary + "\n")


if __name__ == "__main__":
    main()
