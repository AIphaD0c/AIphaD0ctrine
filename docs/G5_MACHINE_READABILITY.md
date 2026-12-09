# G5 — Machine Readability & Indexation

Proposed for Carbon review, 2026-12-09.
Base: `9b188492f4cad2bdfd3952bca69aa9e943c73478` (merged G4, PR #64).

G5 extends the existing C2 build audit, not a new workflow or external
search integration. G1–G4 source and rendered validators remain mandatory.
The same discoverability.json and summary.md artifacts now include G5
graph and navigation metrics. The legacy C2 schema version and existing
metric keys remain intact for C4 consumers; missing G5 data in historical
reports is not a zero or a pass.

## Checks

- Include PETA_FAB and all reviewed watch pages in canonical page coverage
  (44 indexable content pages at the current empty approved-video registry).
- Build the expected typed entity inventory from canonical signal,
  VIAL, PETA_FAB and approved video sources. Validate actual rendered
  JSON-LD across pages: one typed definition at each owning canonical
  page, no unknown IDs, no conflicting types. Repeated references are
  intentional and not counted as duplicate definitions.
- Check normal static anchor paths from the canonical homepage to all
  indexable pages, archive-local link targets and fragment IDs, unique
  HTML IDs, canonical and Open Graph URL consistency. External links
  are not probed or treated as verified by this check.
- Confirm the sitemap contains the expected indexable canonical page set.
  Two existing static Google verification files are separately recognized
  only if the source and generated contents match their verification
  filenames; they are not counted as content pages. Other extra entries,
  including the search UI and assets, fail validation. The reviewed simple
  robots policy remains unchanged. G4 additionally validates the video sitemap,
  release gate and scheduled-ID nonexposure.
- Preserve the noindex search UI and existing search-index/browser tests.

Current expected entity inventory: one artist, 35 works, 43 recordings,
six conceptual playlists and one album = 86 stable local IDs, plus one
per approved watch page. These are source expectations, not measured
search results; only a successful rendered audit can report definitions
actually found. C2 remains a deployment gate, and G5 errors are C2 errors.
G6 will integrate the added metrics into C4 reporting under separate review.

## Crawl policy boundary

The current generated project robots.txt allows all paths and advertises
the main sitemap, plus the video sitemap only when populated. G5 checks
this exact simple policy; a later policy change requires reviewed changes
to its contract rather than silently extending permissions. It does not
claim a general robots exclusion protocol implementation or alter crawler
permissions. GitHub Pages is hosted under a project path; the effective
origin-root robots.txt, live HTTP response headers and real crawler access
are not measured. No assertion that Googlebot, Bingbot, AI crawlers or
other agents actually fetched, indexed or trained on the content.
Search Console, webmaster tools and provider-side analytics require
separate authorization. Technical readiness is distinct from indexing,
algorithmic distribution and independent organic resonance.

## Verification

Run the new offline tests and existing full suite, then the actual site
build and C2 audit. Required D1, build, CodeQL and Carbon review remain
mandatory. No canonical content, source video IDs, policy, permissions,
credentials, workflow, provider quotas, external writes or manual
workflow dispatch are introduced by G5.
