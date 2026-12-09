# G1 — Canonical Identity

Proposed for Carbon review, 2026-12-09. Base revision:
`44dbbb3e5096f2fc21478934738309d957152bc7` (merged G0, PR #60).

The canonical artist is AIphaD0c, represented by the stable entity
`https://aiphad0c.github.io/AIphaD0ctrine/#artist`. The homepage declares
one MusicGroup object. Every canonical MusicRecording references that ID
without duplicating a second artist identity. The existing MusicGroup
type is retained; no claims about members, legal identity or authorship
are added. Existing lyrics, titles, canonical URLs and album metadata
are unchanged. G3 will address work/recording/release distinctions.

## Provenance and boundaries

The registry holds five public artist profiles. SoundCloud and YouTube
were already registered in the G0 source. Instagram, Spotify and Apple
Music were explicitly supplied as official artist URLs by Carbon on
2026-12-09; Spotify sharing parameters were removed. The three new
links are **Carbon-attested, not independently provider-verified**.
The public sameAs assertion is a proposed owner-authorized canonical
identity assertion, subject to Carbon review of this PR, not evidence
that a third party has authenticated ownership. No guessed profile or
private account is included. Unknown profiles must be omitted, not
fabricated. GitHub is a repository resource, not a sameAs artist profile.
No legal composer-credit or personal metadata is copied.

G1 does not assert independent profile verification, reciprocal links,
live reachability, actual indexing, search rank, or Knowledge Panel
eligibility. G2 remains responsible for public cross-platform verification
and any approved visible link/backlink changes. If a link is disputed,
remove it from the public registry through a reviewed change.

## Compatibility and acceptance

Existing string-valued profiles remain readable by C1/C3. C1 continues
to probe only the two previously monitored artist profiles; no additional
provider probes or permissions are introduced. C3's own-URL set naturally
includes the newly registered official profiles, without additional
queries or changed inference budgets. The build's existing source and
compiled-catalog validation now includes G1: exact public HTTPS profile
host/path shapes, typed dated evidence, unique profile URLs, stable ID,
exact homepage sameAs set and all rendered signal artist references.
Unknown, incomplete or malformed source evidence blocks publication.

Run offline:
```sh
python -m unittest discover -s tests -p 'test_artist_identity.py' -v
python scripts/validate_catalog.py --source .
python scripts/validate_catalog.py --source . --built _site
```
The last command requires the actual Jekyll build output. CI must run
the existing full suite, D1 policy, CodeQL, site build and browser smoke
tests. No policy, workflow, credentials, release state, external profile
or main branch is modified by this proposal. No manual dispatch or paid
API call. Independent review, current checks and Carbon merge required.
