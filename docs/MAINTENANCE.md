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
