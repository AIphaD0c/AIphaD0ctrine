"""G3: fail-closed validation of semantic recording, work and collection IDs.

Derive identities from existing canonical page addresses, not inferred
commercial releases. Validate ordered memberships against the source.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import yaml

from validate_artist_identity import ARTIST, ARTIST_ID, HOME, single_jsonld

PETA = HOME + "peta-fab/"
ARTIST_REF = {"@id": ARTIST_ID, "@type": "MusicGroup", "name": ARTIST}
CONTEXT = "https://schema.org"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
FRONT_MATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)


def signal_url(slug):
    return HOME + "signals/" + slug + "/"


def vial_url(number):
    return HOME + f"vial{number}.html"


def read_transmission(root: Path):
    match = FRONT_MATTER.match((root / "peta-fab.md").read_text(encoding="utf-8"))
    if not match:
        raise ValueError("PETA_FAB front matter missing")
    meta = yaml.safe_load(match.group(1))
    if (not isinstance(meta, dict) or meta.get("semantic_album") != "peta_fab"
            or meta.get("permalink") != "/peta-fab/"):
        raise ValueError("PETA_FAB semantic album declaration invalid")
    return meta.get("transmission_tracks")


def transmission_errors(tracks, signals):
    if not isinstance(tracks, list) or not tracks:
        return ["G3: PETA_FAB transmission must be a nonempty ordered list"]
    known = {s["slug"] for s in signals}
    keys = set()
    originals = set()
    errors = []
    for position, track in enumerate(tracks, 1):
        if not isinstance(track, dict) or set(track) != {"key", "title", "original_slug"}:
            errors.append(f"G3: invalid PETA_FAB entry {position}")
            continue
        key, title, original = track["key"], track["title"], track["original_slug"]
        if not isinstance(key, str) or not SLUG.fullmatch(key) or key in keys:
            errors.append(f"G3: invalid or duplicate PETA_FAB recording key at {position}")
        else:
            keys.add(key)
        if not isinstance(title, str) or not title.strip() or "<script" in title.casefold():
            errors.append(f"G3: missing or invalid PETA_FAB title at {position}")
        if original is None:
            if key != "t-before-zero" or title != "t<0" or position != 1:
                errors.append("G3: only the registered instrumental intro has no original signal")
        elif not isinstance(original, str) or original not in known or original in originals:
            errors.append(f"G3: invalid or duplicate original signal at {position}")
        else:
            originals.add(original)
            if key != original:
                errors.append(f"G3: PETA_FAB recording key must remain bound to original slug at {position}")
    if not tracks or not isinstance(tracks[0], dict) or tracks[0].get("key") != "t-before-zero":
        errors.append("G3: PETA_FAB instrumental intro missing")
    return errors


def item_list(items):
    return {"@type": "ItemList", "itemListElement": [
        {"@type": "ListItem", "position": position, "item": item}
        for position, item in enumerate(items, 1)
    ]}


def expected_recording(signal):
    url = signal_url(signal["slug"])
    number = signal["vial"]
    return {
        "@context": CONTEXT, "@type": "MusicRecording",
        "@id": url + "#recording", "name": signal["title"], "url": url,
        "byArtist": ARTIST_REF,
        "recordingOf": {"@type": "MusicComposition", "@id": url + "#work",
                        "name": signal["title"]},
        "inPlaylist": {"@type": "MusicPlaylist",
                       "@id": vial_url(number) + "#collection", "name": f"VIAL.{number}"},
    }


def expected_vial(number, signals):
    members = sorted((s for s in signals if s["vial"] == number), key=lambda s: s["order"])
    url = vial_url(number)
    return {
        "@context": CONTEXT, "@type": "MusicPlaylist", "@id": url + "#collection",
        "name": f"VIAL.{number}", "url": url, "numTracks": len(members),
        "track": item_list([
            {"@type": "MusicRecording", "@id": signal_url(s["slug"]) + "#recording",
             "name": s["title"]} for s in members
        ]),
    }


def expected_peta(tracks):
    items = []
    for track in tracks:
        original = track["original_slug"]
        work = {"@type": "MusicComposition"}
        if original:
            work["@id"] = signal_url(original) + "#work"
        else:
            work.update({"@id": PETA + "#work-" + track["key"], "name": track["title"]})
        items.append({
            "@type": "MusicRecording", "@id": PETA + "#recording-" + track["key"],
            "name": track["title"], "byArtist": ARTIST_REF,
            "inAlbum": {"@id": PETA + "#album"}, "recordingOf": work,
        })
    return {
        "@context": CONTEXT, "@type": "MusicAlbum", "@id": PETA + "#album",
        "name": "PETA_FAB", "genre": ["Rock", "Power metal"], "url": PETA, "byArtist": ARTIST_REF,
        "numTracks": len(items), "track": item_list(items),
    }


class TransmissionLinks(HTMLParser):
    """Read only the ordered transmission list; check actual visible link labels."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.active = False
        self.sections = 0
        self.in_item = False
        self.items = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "ol" and "transmission-tracks" in values.get("class", "").split():
            self.active = True
            self.sections += 1
        elif self.active and tag == "li":
            self.in_item = True
            self.items.append({"hrefs": [], "text": []})
        elif self.active and self.in_item and tag == "a":
            self.items[-1]["hrefs"].append(values.get("href"))

    def handle_data(self, data):
        if self.active and self.in_item:
            self.items[-1]["text"].append(data)

    def handle_endtag(self, tag):
        if self.active and tag == "li":
            self.in_item = False
        elif self.active and tag == "ol":
            self.active = False


def rendered_semantic_errors(built, vials, signals, tracks):
    errors = []
    def check(path, expected, *, allow_image=False):
        try:
            actual = single_jsonld(path)
            if allow_image:
                image = actual.pop("image", None)
                if not isinstance(image, str) or not image.startswith(HOME + "assets/images/"):
                    errors.append(f"G3: missing or invalid image on {path}")
            if actual != expected:
                errors.append(f"G3: semantic identity or membership mismatch on {path}")
        except (OSError, ValueError) as exc:
            errors.append(f"G3: cannot read semantic metadata on {path}: {exc}")
    for signal in signals:
        check(built / "signals" / signal["slug"] / "index.html",
              expected_recording(signal), allow_image=True)
    for vial in vials:
        number = vial["number"]
        check(built / f"vial{number}.html", expected_vial(number, signals), allow_image=True)
    path = built / "peta-fab" / "index.html"
    check(path, expected_peta(tracks))
    try:
        parser = TransmissionLinks()
        parser.feed(path.read_text(encoding="utf-8"))
        parser.close()
        expected = [
            {"hrefs": ["/AIphaD0ctrine/signals/" + row["original_slug"] + "/"]
                       if row["original_slug"] else [],
             "text": row["title"] if row["original_slug"] else row["title"] + " · instrumental"}
            for row in tracks
        ]
        actual = [{"hrefs": item["hrefs"], "text": " ".join("".join(item["text"]).split())}
                  for item in parser.items]
        if parser.sections != 1 or actual != expected:
            errors.append("G3: PETA_FAB visible order, titles or original links differ from metadata")
    except (OSError, ValueError) as exc:
        errors.append(f"G3: cannot validate PETA_FAB visible list: {exc}")
    return errors


def validate_semantics(source: Path, built: Path | None, vials, signals):
    try:
        tracks = read_transmission(source)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return [f"G3: cannot read PETA_FAB source: {exc}"]
    errors = transmission_errors(tracks, signals)
    if built is not None and not errors:
        errors.extend(rendered_semantic_errors(built, vials, signals, tracks))
    return errors
