#!/usr/bin/env python3
"""Build-only WebP optimization; originals remain untouched for <picture> fallback."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

from PIL import Image, ImageOps, UnidentifiedImageError

IMG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE | re.DOTALL)
SRC_RE = re.compile(r"\bsrc\s*=\s*([\"'])(.*?)\1", re.IGNORECASE | re.DOTALL)
SUPPORTED = {".png", ".jpg", ".jpeg"}


def optimize_assets(root: Path) -> dict[str, int]:
    assets = root / "assets" / "images"
    summary = {"inspected": 0, "optimized": 0, "original_bytes": 0, "webp_bytes": 0}
    if not assets.exists():
        return summary
    for source in sorted(assets.rglob("*")):
        if not source.is_file() or source.suffix.lower() not in SUPPORTED:
            continue
        summary["inspected"] += 1
        target = source.with_suffix(".webp")
        if target.exists():
            continue
        try:
            with Image.open(source) as image:
                image = ImageOps.exif_transpose(image)
                if image.mode not in {"RGB", "RGBA"}:
                    image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                image.save(target, "WEBP", quality=86, method=6)
        except PermissionError:
            # A build permission regression must fail CI, not silently skip images.
            raise
        except (OSError, ValueError, UnidentifiedImageError) as exc:
            target.unlink(missing_ok=True)
            print(f"SKIP {source.relative_to(root)}: {exc}")
            continue
        source_bytes = source.stat().st_size
        webp_bytes = target.stat().st_size
        if webp_bytes >= source_bytes * 0.90:
            target.unlink()
            continue
        summary["optimized"] += 1
        summary["original_bytes"] += source_bytes
        summary["webp_bytes"] += webp_bytes
        print(f"WEBP {source.relative_to(root)}: {source_bytes} -> {webp_bytes} bytes")
    return summary


def local_image_path(root: Path, page: Path, source_url: str, baseurl: str) -> Path | None:
    parts = urlsplit(source_url)
    if parts.scheme or parts.netloc or not parts.path:
        return None
    url_path = unquote(parts.path)
    if url_path.startswith("/"):
        prefix = baseurl.rstrip("/") + "/"
        if not url_path.startswith(prefix):
            return None
        relative = url_path[len(prefix):]
        resolved = (root / relative).resolve()
    else:
        resolved = (page.parent / url_path).resolve()
    if not resolved.is_relative_to(root.resolve()):
        return None
    return resolved


def add_webp_fallbacks(root: Path, baseurl: str) -> int:
    changes = 0
    for page in root.rglob("*.html"):
        content = page.read_text(encoding="utf-8")

        def substitute(match: re.Match[str]) -> str:
            nonlocal changes
            tag = match.group(0)
            src = SRC_RE.search(tag)
            if not src:
                return tag
            original_url = src.group(2)
            local = local_image_path(root, page, original_url, baseurl)
            if local is None or not local.with_suffix(".webp").is_file():
                return tag
            parsed = urlsplit(original_url)
            webp_url = urlunsplit(parsed._replace(path=str(Path(parsed.path).with_suffix(".webp"))))
            changes += 1
            return f'<picture><source srcset="{webp_url}" type="image/webp">{tag}</picture>'

        converted = IMG_RE.sub(substitute, content)
        if converted != content:
            page.write_text(converted, encoding="utf-8")
    return changes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("_site"))
    parser.add_argument("--baseurl", default="/AIphaD0ctrine")
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error(f"Site directory not found: {args.root}")
    summary = optimize_assets(args.root)
    updated = add_webp_fallbacks(args.root, args.baseurl)
    print(f"Inspected {summary['inspected']} images, optimized {summary['optimized']}, updated {updated} HTML references")
    if summary["original_bytes"]:
        saved = (1 - summary["webp_bytes"] / summary["original_bytes"]) * 100
        print(f"WebP payload reduction across optimized assets: {saved:.1f}%")


if __name__ == "__main__":
    main()
