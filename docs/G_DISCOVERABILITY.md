# Phase G — Signal Discoverability & Entity Consolidation

G0 baseline, proposed for Carbon review, 2026-12-09.
Source revision: `b56ec1963ed2f5bec5cf20d09de95437153d576f`.
Machine-readable snapshot: [G0_baseline.json](G0_baseline.json).

**One signal. Multiple carriers. Unambiguous origin.**
G removes technical obstacles to reception; it does not manufacture reception.
No new authority is granted. D1, D2 v1.5 and D3 remain controlling. Carbon
reviews every canonical or policy change; Silicon prepares reviewable
development PRs only. No self-approval, direct main writes, merges, paid
promotion, artificial engagement, credentials or new external API use.

## G0 — observed baseline

All 34 signal front matters, the six VIAL registrations, the profile
registry, configuration, robots directive, default/signal/VIAL layouts and
PETA_FAB page were inspected at the pinned revision. The source catalogue
has 5/5/5/6/5/8 signals per VIAL respectively; 33 have archived lyrics.
Artefact is deliberately not archived. The existing per-track metadata
supports SoundCloud, Spotify and Apple Music URLs, but zero tracks register
one at this revision. All six VIALs have registered SoundCloud playlists.
Ten tracks have YouTube video identifiers: two without a future schedule
(Vestigial mind and Qbit), eight scheduled for 2026-12-18T10:00:00Z in source.
This is not a provider-side availability attestation. Future video IDs are
not duplicated in this report.

| Surface | Evidence at G0 | Remaining gap |
|---|---|---|
| GitHub | Repository readable through connector, revision pinned | Artist account profile/backlink not verified |
| GitHub Pages | Public homepage read, canonical/OG and MusicRecording templates inspected | Live sitemap and PETA_FAB page read unavailable; rendered SEO audit not repeated |
| SoundCloud | Registered artist URL and six playlist URLs in source | Direct read and backlink unverified |
| YouTube | Registered artist URL, 10 track video IDs and PETA_FAB links in source | Direct read, internal search, backlinks and playback unverified |
| Instagram | No artist URL in registry, no verified result in sampled search | Carbon supplies official public profile |
| Spotify | No artist URL in registry, no verified result in sampled search | Carbon supplies official artist URL |
| Apple Music | PETA_FAB album URL in source | Artist URL and live album read unverified |

Sources: `_data/artist_platforms.yml`, `_data/vials.yml`,
`_signals/*.md`, `_config.yml`, `robots.txt`, `index.md`,
`_layouts/default.html`, `_layouts/signal.html`, `_layouts/vial.html`,
`peta-fab.md`. A registered URL is not newly verified provider identity.
Unknown means unknown, not absent or removed.

PETA_FAB is a nine-entry transmission, eight linked original signals
and one instrumental intro. Its album, concert film, intro video and
playlist are distinct objects. The source links do not themselves prove
public availability or indexing. Preserve original and live recording
identity separately. In particular, preserve the source spelling
"Waisted Time" on PETA_FAB and "Wasted time" in the original archive;
do not silently reconcile either.

### Observation axes (never interchangeable)

* **Technical readiness:** canonical and OG templates, sitemap plugin,
  crawl allowance, per-track MusicRecording with artist name. No shared
  stable artist ID, sameAs, standalone album entity or VideoObject in
  the inspected template. Source readiness is not rendered validation.
* **Actual index observation:** public search on 2026-12-09 returned
  [Taiwan music catalogue](https://song.corp.com.tw/searchMV.aspx?keyword=AIphaD0c)
  (PETA_FAB, VIAL.4–5 and singles), [Qobuz VIAL.4](https://www.qobuz.com/ca-en/album/vial4-aiphad0c/myu95bcthq17t)
  and [Amazon Wasted time](https://music.amazon.com.au/albums/B0HBCVS37P).
  No new film or profile index result confirmed in the sampled searches.
  Catalogue listings are not independent endorsements. Search Console
  coverage, impressions, rankings and internal platform search are unknown.
* **Algorithmic distribution:** requires provider-side analytics; not
  independently measured in this public baseline. Private screenshots,
  viewer data and account details are deliberately excluded.
* **Independent organic resonance:** no independently attributable
  mention confirmed in this sample. Exclude own publications, catalogues,
  unrelated names, spam and paid promotion. Unknown is not a global zero.

Qobuz exposes legal composer-credit metadata. Do not copy the identity,
private account links or other personal data into G outputs. Shazam is
a previously reported risk, not independently reverified in G0. G cannot
guarantee anonymity; changes to distributor credits require separate
Carbon decisions and must not falsify rights information.

### Existing C-series evidence

The 2026-12-08 18:26:59 UTC main runs on the pinned revision reported
success: [site](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48130314933),
[D1](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48130314574),
[CodeQL](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48130314821),
[C1](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48130314678),
[C3](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48130314758).
Only run metadata was checked here, not all report payloads. The latest
C4.5 run [48109799220](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48109799220)
is on older revision `e2889be8518cd1588c9336155a58da38e2d6edf7`.
[Issue #58](https://github.com/AIphaD0c/AIphaD0ctrine/issues/58) remains open
for MusicBrainz coverage; G0 does not resolve it. Run success is not a
health or indexation claim. G6 must preserve revision/age evidence and
distinguish missing data from zero findings.

## Implementation contracts (G1–G7)

Each stage is a separate review boundary. Review the exact base SHA,
current policy, changed files, regression evidence and outstanding
uncertainty. A prior GO does not authorize later stages or a merge.
G0 is docs only; no production template, registry, workflow or canon change.

| Stage | Contract and deliverable | Acceptance gate |
|---|---|---|
| G1 Canonical identity | Extend existing profile registry with typed provenance; one stable artist ID (proposed canonical home URL + #artist); use supported schema type and sameAs only for verified equivalent artist profiles. Repository and album URLs are separate objects, not assumed sameAs. | Generated JSON-LD parseable, one artist ID, all recordings reference it, no guessed/empty/private links, no personal identifiers, existing canon unchanged. Unknown entries omitted from public sameAs. |
| G2 Cross-platform connectivity | Public profile matrix and Carbon checklist; include Instagram, Spotify, Apple Music, YouTube, SoundCloud and GitHub/Pages. Add visible outbound links only after identity evidence; record allowed backlink facilities and manually verified results. | Verified URL and artist identity separately from reachability; unknowns explicit; Carbon performs/approves external edits; no external write automation. Reuse C1 typed checks, preserve existing registered link semantics. |
| G3 Semantic catalogue | Stable recording/work/release IDs, explicit relationships for original vs live versions, verified ISRC/UPC only when supplied; VIAL conceptual grouping is not automatically a commercial release. Preserve titles, order, lyrics, existing URLs. | All 34 current records reference artist and correct parent group; Artefact has no invented lyrics; nine PETA_FAB entries retain original associations; no false release dates or identifiers; validate rendered JSON-LD and catalogue, including new signals dynamically. |
| G4 Audiovisual discovery | Dedicated playable watch pages for verified public film/video objects, VideoObject, stable thumbnail, title, description, upload date and duration only with verified evidence; video sitemap for eligible pages. | Video is prominent and available on watch page, not merely a link; provider-public status and scheduled UTC time both satisfied before emitting indexable watch metadata/sitemap. Missing/private/unlisted or uncertain publication fails closed. No premature exposure; no automatic release or live platform action. Test time boundaries and missing evidence. |
| G5 Machine readability | Extend C2 rendered-site checks for entity graph, URLs, internal links, index eligibility, sitemap and robots consistency; audit current crawler policy without changing it implicitly. | Deterministic offline tests for duplicate/missing IDs, invalid URLs, unknown profiles, broken links, premature video metadata, and prior search/browser behavior; build/deploy regression checks remain required. Actual search indexing reported separately, never guaranteed. |
| G6 Continuous observation | Extend existing C1/C2/C3/C4.5 reporting with G metrics, provenance, revision and age. Keep C3 observation and inference budgets unchanged; no new API calls, schedules, secrets, writes, automatic retries or duplicated pipeline. | Unknown/stale/blocked data explicit; no inferred loss from bot restrictions; catalogue vs organic classifications preserved; C4.3/C4.4 approval and STOP boundaries unchanged; separate proposals for any future authority. |
| G7 Verification | Independent diff and rendered-output review against G0, privacy and regression audit; Carbon acceptance. | Required D1, build, CodeQL and owner review; verify actual GitHub actor and applicable server protections independently; verify current main and post-merge deploy/C1/C2 if approved. Report unresolved evidence and actual indexation separately from completed engineering. |

### Measures and target interpretation

Baseline: 2 external artist profiles registered in source, 0 independently
revalidated in this audit, 0 shared artist references, 34 canonical records,
6 VIAL groups, 0 standalone album entities, 0 VideoObject templates,
10 registered signal videos (8 scheduled), 9 PETA_FAB entries.
Target: all applicable verified profiles and every current canonical record
connected; all confirmed eligible public videos represented. Do not force
six equivalent profiles, six commercial albums or eight public videos when
evidence does not support them. G1–G7 count targets grow with catalogue.
Index coverage, search impressions/clicks, genuine audience and independent
mentions are outcomes, not release gates or promises.

## Carbon inputs and acceptance

Supply the official public Instagram, Spotify artist and Apple Music artist
URLs; confirm profile ownership and backlink visibility where appropriate.
Do not use personal listener-account URLs or infer IDs from names.
If unavailable, leave them unknown; G1 can proceed with verified subset
only after separate review. G0 is complete as a source inventory with
explicit gaps, not as a full platform identity verification. No external
writes, provider API calls or manually dispatched workflows were performed.
No credentials, personal metadata or private analytics stored.
