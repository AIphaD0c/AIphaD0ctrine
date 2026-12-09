# G4 — Audiovisual Discoverability

Proposed for Carbon review, 2026-12-09.
Base `040f337b0631add094fd4e8aec900ebd321e5b7c` (merged G3, PR #63).

## Evidence and admission

The canonical source registers the PETA_FAB film and instrumental intro,
two unscheduled signal videos and eight VIAL.6 scheduled videos
(2026-12-18 10:00 UTC). Direct public YouTube reads on 2026-12-09 were
unavailable. Carbon's earlier report of film publication and Studio
analytics is not a verified exact first-public timestamp, thumbnail or
embedding permission. No upload date, duration, thumbnail verification or
public playback verification is invented. Initial approved watch records:
zero. Existing ordinary links to unscheduled videos and PETA_FAB remain.

The new _videos collection is **approved-only**. Do not add pending
records to it. A reviewed record must identify a canonical registered
video, give its actual first-public UTC timestamp, dated public playback
evidence, exact video thumbnail verified accessible and suitable for
search, title/description and (optional) verified duration. Carbon may
attest a successful logged-out playback and embedding test with exact
metadata; distinguish that from independent provider verification.
Record visibility must be public, not unlisted or private. An approved
PR is required for each entry or batch. Scheduled time must have passed
both at publication and observation and at the build. Merely reaching
18 December cannot admit a record. If evidence becomes stale or video
is removed/private, propose removal through the existing review gates.

Example record below is illustrative only; not a valid live video.
Save actual reviewed data as _videos/<stable-slug>.md. All UTC dates
quoted. For signal sources, source_path is the exact _signals file,
parent_url its existing route and about_id its G3 #recording.
For PETA_FAB film use source_path "peta-fab.md:#album" and about_id
https://aiphad0c.github.io/AIphaD0ctrine/peta-fab/#album; for t<0
use "peta-fab.md:#recording-t-before-zero" and the matching about ID.
```yaml
---
layout: watch
title: "Verified video title"
description: "Verified description"
video_id: "abcdefghijk"
source_path: "_signals/example.md"
parent_url: "/signals/example/"
about_id: "https://aiphad0c.github.io/AIphaD0ctrine/signals/example/#recording"
thumbnail_url: "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg"
upload_date: "2026-12-18T10:00:00Z"
public_verified_at: "2026-12-18T10:01:00Z"
visibility: public
embed_verified: true
thumbnail_verified: true
evidence_type: carbon_public_playback_verified
evidence_url: "https://www.youtube.com/watch?v=abcdefghijk"
---
```

## Implementation

- Dedicated /videos/<slug>/ pages, prominent YouTube privacy-enhanced
  player, canonical and parent links, no autoplay.
- VideoObject with exact ID, first-public timestamp, thumbnail and G1
  artist / G3 recording or album references. Optional duration only if
  evidenced. Video sitemap with exact watch pages and player URLs;
  advertise it in robots.txt only when populated.
- Existing hidden HTML scheduled links are replaced: scheduled video
  IDs must not appear in generated public HTML, XML, JSON, JS or text
  until admitted. This closes a rendered-site exposure, not confidentiality
  of the existing public Git history or source files. No claim that IDs
  already present in the public repository are secret.
- Existing C3 own-resource set includes reviewed admitted videos.
  No new network probes, API calls, workflow schedules or quotas.
- Existing source and compiled catalog validation gates deployment.
  Invalid or future records block the build; the validator checks the
  actual watch-page set, parent backlinks, JSON-LD, both sitemaps and
  scheduled-ID exposure. Direct unsupported local Jekyll invocation
  without validation is not a publication authority.

Google Search Central:
https://developers.google.com/search/docs/appearance/structured-data/video
and https://developers.google.com/search/docs/appearance/video .
Technical eligibility is not evidence that a provider permits playback,
that Google indexed a watch page, or that a video appears in results.

## Carbon acceptance

First review the infrastructure and CI. Then supply exact first-public
UTC timestamps and public playback/thumbnail evidence for the film,
intro, Vestigial Mind and Qbit. VIAL.6 remains blocked until verified
after release. No external publication, private analytics, credentials,
policy or workflow modifications. Full G4 operational completion
requires the actual approved records and successful post-merge deploy.
