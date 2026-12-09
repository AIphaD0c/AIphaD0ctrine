"""G2 offline verification of actual outbound anchors on the rendered homepage."""
from __future__ import annotations

from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

import yaml


class PlatformLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.sections = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "ul" and values.get("id") == "artist-platform-links":
            self.sections += 1
        if tag == "a" and "data-platform" in values:
            self.links.append((values["data-platform"], values.get("href")))


def connectivity_errors(html, registry):
    parser = PlatformLinks()
    parser.feed(html)
    parser.close()
    expected = dict(registry["profiles"], github=registry["repository"])
    errors = []
    if parser.sections != 1:
        errors.append("G2: expected exactly one official platform link section")
    if Counter(parser.links) != Counter(expected.items()):
        errors.append("G2: rendered platform anchors differ from reviewed registry")
    return errors


def validate_connectivity(source: Path, built: Path) -> list[str]:
    try:
        data = yaml.safe_load((source / "_data/artist_platforms.yml").read_text(encoding="utf-8"))
        html = (built / "index.html").read_text(encoding="utf-8")
        return connectivity_errors(html, data)
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        return [f"G2: cannot verify rendered connectivity: {exc}"]
