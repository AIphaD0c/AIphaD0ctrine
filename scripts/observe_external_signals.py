#!/usr/bin/env python3
"""C3: external discovery observations, not proof of independent endorsement."""
from __future__ import annotations

import argparse
import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

import yaml
from validate_catalog import FM_RE, OPTIONAL_LINKS, source_catalog

ARTIST = "AIphaD0c"
PROJECT = "AIphaD0ctrine"
UA = "AIphaD0ctrine-C3/1.0 (https://github.com/AIphaD0c/AIphaD0ctrine)"
TRACKING = {"si", "fbclid", "gclid", "igshid"}
MAX_BODY = 4_000_000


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
    vials, signals, errors = source_catalog(root)
    if errors:
        raise ValueError("; ".join(errors))
    own = set()
    platforms = yaml.safe_load((root / "_data/artist_platforms.yml").read_text())
    for url in platforms["profiles"].values():
        own.add(canonical_url(url))
    for vial in vials:
        own.add(canonical_url(vial["soundcloud_url"]))
    rows = {}
    for song in signals:
        raw = (root / "_signals" / (song["slug"] + ".md")).read_text(encoding="utf-8")
        meta = yaml.safe_load(FM_RE.match(raw).group(1))
        links = [canonical_url(meta[k]) for k in OPTIONAL_LINKS if meta.get(k)]
        own.update(links)
        rows[song["slug"]] = {"title": song["title"], "vial": song["vial"],
                              "registered_release_links": links}
    return rows, own - {None}


def get_json(base, params, headers=None):
    req = Request(base + "?" + urlencode(params),
                  headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})})
    with urlopen(req, timeout=18) as response:
        body = response.read(MAX_BODY + 1)
    if len(body) > MAX_BODY:
        raise ValueError("response exceeds size limit")
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError("unexpected response shape")
    return data


def matches(title, rows):
    return [slug for slug, row in rows.items() if norm(title) == norm(row["title"])]


def evidence(url, provider, kind, slugs=(), source_date=None, target=None):
    url = canonical_url(url)
    if not url:
        return None
    return {"url": url, "provider": provider, "kind": kind, "signals": sorted(set(slugs)),
            "source_date": source_date if isinstance(source_date, str) else None,
            "query_target": target}


def apple(rows, country):
    data = get_json("https://itunes.apple.com/search",
                    {"term": ARTIST, "entity": "song", "country": country, "limit": 200})
    if not isinstance(data.get("results"), list):
        raise ValueError("missing results")
    results = []
    for item in data["results"]:
        if norm(item.get("artistName", "")) != norm(ARTIST):
            continue
        slugs = matches(item.get("trackName", ""), rows)
        if slugs:
            results.append(evidence(item.get("trackViewUrl"), "apple-" + country,
                                    "catalog_discovery", slugs, item.get("releaseDate")))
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
        slugs = matches(item.get("title", ""), rows)
        identifier = item.get("id", "")
        if slugs and re.fullmatch(r"[a-f0-9-]{36}", identifier):
            results.append(evidence("https://musicbrainz.org/recording/" + identifier,
                                    "musicbrainz", "catalog_discovery", slugs,
                                    item.get("first-release-date")))
    return results


def classify_web(url, title, description, own):
    url = canonical_url(url)
    if not url:
        return None
    p = urlsplit(url)
    host, path = p.hostname, p.path.casefold()
    text = title + " " + description
    if not has_artist(text):
        return None
    if (url in own or host == "aiphad0c.github.io"
            or (host == "github.com" and path.startswith("/aiphad0c/"))
            or (host in {"soundcloud.com", "www.soundcloud.com"} and
                path.startswith("/aipha-d0c"))
            or (host in {"youtube.com", "www.youtube.com"} and path.startswith("/@aiphad0c"))):
        return "owned_discovery"
    if re.search(r"\b(?:paid promotion|buy (?:streams|followers|plays)|music promotion services|"
                 r"guaranteed (?:streams|plays)|sponsored placement|submit your music)\b",
                 text, re.I):
        return None
    if host in {"open.spotify.com", "music.apple.com", "soundcloud.com", "www.soundcloud.com",
                "youtube.com", "www.youtube.com", "youtu.be", "music.youtube.com",
                "shazam.com", "www.shazam.com", "musicbrainz.org", "deezer.com",
                "www.deezer.com", "tidal.com", "listen.tidal.com", "bandcamp.com"}:
        if "/playlist/" in path or "/sets/" in path or path == "/playlist":
            return "playlist_candidate"
        return "platform_discovery"
    # Unknown ownership, paid status and context must be manually verified.
    return "independent_candidate"


def brave(query, target, rows, own, key):
    data = get_json("https://api.search.brave.com/res/v1/web/search",
                    {"q": query, "count": 10, "search_lang": "en",
                     "text_decorations": "false"},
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


def query_plan(rows, now, batch=8):
    keys = sorted(rows)
    start = (now.date().toordinal() * batch) % max(1, len(keys))
    selected = [keys[(start + i) % len(keys)] for i in range(min(batch, len(keys)))]
    return [(ARTIST, '"' + ARTIST + '"'), (PROJECT, '"' + PROJECT + '"'),
            ("PETA_FAB", '"' + ARTIST + '" "PETA_FAB"')] + [
        (slug, '"' + ARTIST + '" "' + rows[slug]["title"].replace('"', '') + '"')
        for slug in selected]


def collect(rows, own, now, key=None, offline=False):
    coverage, observations = [], []

    def run(name, target, fn):
        if offline:
            coverage.append({"provider": name, "target": target, "status": "offline"})
            return
        try:
            values = [v for v in fn() if v is not None]
            observations.extend(values)
            coverage.append({"provider": name, "target": target, "status": "ok",
                             "matched": len(values)})
        except Exception as exc:
            # Never include exception strings: a URL or error could contain credentials.
            coverage.append({"provider": name, "target": target, "status": "unavailable",
                             "error_type": type(exc).__name__})

    for country in ("fi", "us"):
        run("apple-" + country, ARTIST, lambda country=country: apple(rows, country))
    run("musicbrainz", ARTIST, lambda: musicbrainz(rows))
    for target, query in query_plan(rows, now):
        if not key:
            coverage.append({"provider": "brave", "target": target,
                             "status": "offline" if offline else "not_configured"})
        else:
            run("brave", target, lambda: brave(query, target, rows, own, key))
    return coverage, observations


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


def report(rows, coverage, observations, previous, now):
    stamp = now.isoformat(timespec="seconds")
    current, ledger = merge_observations(observations, previous, stamp)
    for slug, row in rows.items():
        relevant = [e for x in current for e in x["evidence"] if slug in e["signals"]]
        row["publication"] = "registered_link" if row["registered_release_links"] else "not_registered"
        row["discovery"] = ("observed" if any(e["kind"] in {"catalog_discovery",
                            "platform_discovery", "owned_discovery"} for e in relevant)
                            else "not_observed_this_run")
        row["independent_detection"] = ("candidate_requires_review" if any(e["kind"] in {
            "independent_candidate", "playlist_candidate"} for e in relevant)
            else "not_verified")
    return {"schema_version": 1, "checked_at_utc": stamp, "coverage": coverage,
            "signals": rows, "observations": current, "ledger": ledger,
            "limitations": ["Search results are not proof of actual indexing or listening.",
                            "Candidates are not verified organic mentions.",
                            "Absent results and unavailable sources do not imply absence."]}


def render(result):
    from collections import Counter
    counts = Counter(c["status"] for c in result["coverage"])
    observations = result["observations"]
    candidates = [x for x in observations if any(e["kind"].endswith("_candidate")
                                                 for e in x["evidence"])]
    lines = ["# C3 — External signal observations", "", result["checked_at_utc"], "",
             f"- Canonical signals: {len(result['signals'])}",
             f"- Source/query coverage: {dict(counts)}",
             f"- Unique URLs observed: {len(observations)}",
             f"- New URLs relative to retained baseline: {sum(x['new'] for x in observations)}",
             f"- Independent/playlist candidates requiring review: {len(candidates)}",
             "- Verified organic mentions: not automatically determined.", "",
             "No result is not proof of absence. See JSON for coverage, source dates, URLs and signal attribution.",
             "Untrusted search snippets are not retained or rendered.", ""]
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
    if args.previous and args.previous.is_file():
        try:
            data = json.loads(args.previous.read_text(encoding="utf-8"))
            if data.get("schema_version") == 1 and isinstance(data.get("ledger"), list):
                previous = data["ledger"]
        except (OSError, ValueError, AttributeError):
            pass
    now = datetime.now(timezone.utc)
    coverage, observations = collect(rows, own, now, os.getenv("BRAVE_SEARCH_API_KEY"), args.offline)
    result = report(rows, coverage, observations, previous, now)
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
