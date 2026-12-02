# AIphaD0ctrine — site maintenance (Phase A)

The repository is the source of truth for the AIphaD0ctrine Jekyll website.
Lyrics and canonical titles are never modified by automation.

## Pipeline

The Site build and deployment workflow runs tests, Jekyll with jekyll-sitemap,
converts suitable PNG/JPEG images to smaller WebP alternatives in the built
output only, verifies the sitemap and page links, and uploads a verified
artifact. Pull requests are checked but never published.

Until Settings → Pages → Build and deployment → Source is changed to
GitHub Actions, GitHub Pages continues to publish from main via the existing
branch publishing route; this preserves availability during the migration.

The pipeline detects the actual Pages build_type through the GitHub API and
deploys the artifact automatically when it equals workflow. After switching
Source to GitHub Actions, run the workflow once through Actions → Run workflow.
Future pushes to main publish automatically.

The generated sitemap.xml comes from the jekyll-sitemap plugin. The old
bot-commit sitemap workflow and script were removed to prevent double writers.

## Image policy

Original cover assets are never overwritten. Build-only WebP versions are
emitted if 10% smaller; built HTML gets picture/source tags with PNG/JPEG
fallbacks. The uploaded audio/artwork metadata are not affected.

## Security

Dependabot checks Python and GitHub Actions dependencies weekly. CodeQL scans
Python automatically. Workflow action references are pinned to immutable
commit hashes. AIphaD0m code is excluded from the generated website but remains
accessible in the public GitHub repository.

## Local checks

    python -m pip install -r requirements-site.txt
    python -m unittest discover -s tests -p test_site_pipeline.py
    python scripts/optimize_site_images.py --root _site
    python scripts/validate_site.py --root _site


## Phase B — Single-source signal archive

Each `_signals/<slug>.md` entry contains a single canonical copy of the
original lyrics and metadata: `title`, `vial` (number), `order` (1-based),
`layout: signal`, and `lyrics_status: archived`. If lyrics were absent in
the original archive, use `lyrics_status: not_archived` and leave the body
empty. Artefact in VIAL.5 is intentionally empty.

VIAL-specific image and verified SoundCloud album playlist URLs are in
`_data/vials.yml`. A new VIAL needs one small `vialN.md` wrapper containing
`layout: vial`, `vial: N`, and `permalink: /vialN.html`; no manual track
lists are required. The homepage always displays the latest numbered VIAL.
The lyrics index and individual /signals/<slug>/ pages update automatically.

Do not invent song streaming links. Optionally add verified per-track URLs as
`soundcloud_url`, `apple_music_url`, or `spotify_url` in the relevant
signal's front matter. The track page displays only non-empty verified links,
and links to its parent VIAL playlist.

The output includes per-track canonical URLs, image previews, and
schema.org MusicRecording JSON-LD. The original VIAL URLs are unchanged.
GitHub Actions checks every registered track, lyric excerpt, VIAL page,
sitemap entry, and streaming link format before publication.

After changing a signal, the GitHub Actions workflow builds and publishes
from main without manually updating index.md, lyrics.md or a vialN.md list.

Local verification:

    python -m pip install -r requirements-site.txt
    python -m unittest discover -s tests -p 'test_*.py' -v
    python scripts/validate_catalog.py --source .
    python scripts/validate_catalog.py --source . --built _site

Pages Source was changed to GitHub Actions on 2026-12-01.
