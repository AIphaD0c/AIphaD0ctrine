# G2 — Cross-Platform Connectivity

Proposed for Carbon review, 2026-12-09.
Base: `518876d63dbc275b0e694f3806d615697cf627d5` (merged G1, PR #61).
Identity and provenance remain in [artist_platforms.yml](../_data/artist_platforms.yml).
G2 does not upgrade Carbon-attested URLs to independent verification.

## Canonical outbound links

The homepage renders normal HTML anchors for the five registered artist
profiles plus the GitHub repository. The labels identify the artist and
platform. No JavaScript, tracking links, link aggregator or redirects are
needed. The existing G1 sameAs graph and canonical artist ID are unchanged;
the repository is a separate resource. An offline build check compares
the rendered anchors to the approved registry. Unknown profile links are
not fabricated. No external profile or repository settings are changed.

## Evidence matrix — 2026-12-09

Public homepage read succeeded; the observed pre-G2 page displayed
SoundCloud and YouTube links. All five direct provider profile reads
were unavailable through the public web tool. This is a tool access
limitation, not HTTP proof of loss or missing links. The repository API
reported homepage=null, so the repository About website field is unset.
No platform account settings were accessed. Actual public backlink
visibility remains unverified. Outbound G2 links are proposed until
merge and successful deploy.

| Surface | Identity evidence | Backlink observation | Carbon action |
|---|---|---|---|
| GitHub | Repository readable through connector | About website field unset (API homepage=null) | Repository About settings: set Website to canonical home |
| Instagram | Carbon-attested public URL | Direct read unavailable; unknown | Edit profile > Links > Add external link in app; set canonical home |
| YouTube | G0/G1 registered artist channel | Direct read unavailable; unknown | YouTube Studio > Customization > Profile > Links; canonical home first |
| SoundCloud | G0/G1 registered artist profile | Direct read unavailable; unknown | Edit profile > Web Links; add canonical home |
| Spotify | Carbon-attested artist URL | Direct read unavailable; unknown | Spotify for Artists > View Profile > About > More Info; add official Instagram if not present. Arbitrary website link not documented as supported |
| Apple Music | Carbon-attested artist URL | Direct read unavailable; unknown | Artist Content > Artist Page; use accurate public pseudonym/details only. Do not insert website URL in artist details; Apple guidelines prohibit website URLs |

Canonical backlink to use where supported:
https://aiphad0c.github.io/AIphaD0ctrine/

Public confirmation: after saving, inspect each logged-out profile and
the actual link destination. Record observation date, source and outcome
in a later reviewed update. A login wall, HTTP restriction or missing
tool response stays unknown. Do not change handles, request new accounts,
reveal legal identity, or add personal profile URLs. A Spotify-to-Instagram
link is an indirect path to the archive, not a direct backlink. Apple
Music remains a valid outbound carrier even without a backlink feature.

Provider documentation consulted 2026-12-09:
- [YouTube channel profile and links](https://support.google.com/youtube/answer/2657964)
- [SoundCloud profile web links](https://help.soundcloud.com/hc/en-us/articles/115003449407-Profile-Description-Web-Links-and-Location)
- [Spotify supported social links](https://support.spotify.com/us/artists/article/adding-social-media-links-to-your-spotify-artist-profile/)
- [Apple artist page guidelines](https://artists.apple.com/support/3390-view-guidelines-for-artist-profile)
- [Apple artist content and profile](https://artists.apple.com/support/3391-artist-content-profile)
Instagram menu guidance is based on current public secondary instructions;
verify in the app. No provider-side identity proof is asserted.

## C-series compatibility

C1's existing eight target registrations remain unchanged (two artist
profiles, six VIAL playlists). No new provider probe, credential,
network scope, schedule or quota is added. C3's own-URL evidence is
extended using the existing canonical registry, explicitly named PETA_FAB
links and registered unscheduled signal videos. Recognize equivalent
YouTube video/playlist URLs and Apple artist/album IDs across storefronts;
do not infer ownership of other videos, Apple album track URLs, third-party
playlists, similarly named handles or Instagram post IDs. Instagram
unknown-author posts are platform discoveries, not verified endorsements.
Scheduled video IDs are excluded until separately reviewed release evidence.
No Brave URLs are persisted; query counts, inference limits and C4 gates
are unchanged. Existing C3 name/description matching still applies.

## Acceptance

- Rendered homepage has exactly the registered five artist profile links,
  validated against source rather than hardcoded URLs. The repository URL
  remains registered for tooling but is intentionally not repeated as a
  self-link on the site.
- G1 canonical graph, source catalog, existing search and security checks
  continue to pass. C3 regression tests cover ownership equivalence and
  negative cases without network use.
- Backlink evidence gaps are explicit; no claim that external accounts
  were edited or fully verified. G2 repository deliverable may be reviewed
  separately from Carbon's outstanding external tasks.
- No D2/D3 change, direct main write, autonomous approval, provider API
  call or manual workflow dispatch. Carbon reviews required checks and
  merges; actual deploy/C1/C2 evidence is assessed afterward.
