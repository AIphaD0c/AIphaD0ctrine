# G3 — Semantic Signal Catalog

Proposed for Carbon review, 2026-12-09.
Base: `7864473883e81d9f6a4e6642c3d3723202a11aed` (merged G2, PR #62).

## Identity contract

A canonical signal page remains the source of its title, text, VIAL and
order. It describes a MusicRecording with stable fragment #recording
and a MusicComposition with fragment #work. Both are derived from the
existing canonical page URL; neither requires a new route. All recordings
retain the G1 artist reference. Do not equate this local catalogue ID
with an ISRC, ISWC, provider recording ID or legal authorship attestation.
Artefact has no archived lyrics; no lyrics, composer, duration, dates or
rights details are invented. The composition node is the local work
identity, not a declaration of who wrote its music.

Every VIAL is represented as MusicPlaylist at its existing URL +
#collection, with ordered references to current canonical recordings.
The existing six SoundCloud playlist registrations support that grouping.
The concept archive is not assumed to be identical to commercial album
editions. This replaces the earlier blanket inAlbum assertion with
inPlaylist. Known external VIAL.4/5 catalogue listings are not enough
to establish exact edition/recording equivalence for all source signals;
separate reviewed MusicAlbum/MusicRelease IDs may be added when the
specific edition, sequence and recording evidence are available.

PETA_FAB is a MusicAlbum at /peta-fab/#album, based on the canonical
nine-part transmission and its registered Apple Music album link.
The track front matter is the single source for the visible sequence
and semantic album graph. Eight live manifestations use distinct
/ peta-fab/ #recording-<key> identifiers (without spaces) but refer
to the existing original signal #work IDs. The instrumental t<0
has its own #work-t-before-zero and #recording-t-before-zero.
Keep the source spelling "Waisted Time" on PETA_FAB and "Wasted time"
on the original page. No assumption of identical masters. No new
release/ISRC/UPC/date assertions; a platform-specific MusicRelease
requires further verified edition metadata. The existing external
album/film/playlist links stay unchanged.

Current graph: 34 canonical recordings and works, nine additional
PETA_FAB recordings, one additional instrumental work, six playlists,
one album, one artist. A recording count is not a play count or claim
that every recording is independently indexed or streamable.

## Verification

The existing build's catalog validator now checks source transmission
keys and original associations, rendered JSON-LD identity, ordered
VIAL/album membership, and actual PETA_FAB visible list labels/links.
It rejects conflated recording IDs, invented album/date fields and
wrong/missing links. Existing G1/G2 validation remains active.
Five offline regression tests cover the source sequence, distinct
versions, grouping, invalid associations and rendered graph.
Run:
```sh
python -m unittest discover -s tests -p 'test_semantic_catalog.py' -v
python scripts/validate_catalog.py --source .
python scripts/validate_catalog.py --source . --built _site
```
Full Jekyll build and required CI must pass before Carbon merge.

Schema vocabulary: https://schema.org/MusicRecording,
https://schema.org/MusicComposition, https://schema.org/MusicPlaylist,
https://schema.org/MusicAlbum and https://schema.org/ItemList.
No policy, credentials, workflow, provider or private data changes.
No search-engine indexing or rich-result outcome is claimed.
