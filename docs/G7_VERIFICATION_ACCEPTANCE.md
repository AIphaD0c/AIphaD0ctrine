# G7 — Verification & Conditional Acceptance

Proposed for Carbon review, 2026-12-09. Audited revision `f15411ca6533acd15f18748e1464f61f9c574a96`.
Baseline `b56ec1963ed2f5bec5cf20d09de95437153d576f`. This is a separate
read-only evidence review by AIphaC0d, not independent human approval or
an external security certification. See [G7 evidence snapshot](G7_evidence.json).
Acceptance of this documentation does not waive unresolved gates.

## G0–G6 comparison

The full GitHub compare reports 18 commits, 41 changed files, no changes
to _signals, D2 constitution, D3 guard, or workflow definitions. PRs
#60–#66 were authored by AIphaC0d and merged by AIphaD0c. Source inventory
remains 34 signals, 33 archived lyrics, six VIALs and nine PETA_FAB tracks.
Registered artist profiles increased from two to five; stable local IDs
now represent 35 works, 43 recordings, six playlists, one album and one
artist. Commercial release/ISRC equivalence is not assumed. No individual
signal audio links were added. G4 approved watch pages remain zero.
No scheduled video identifiers, personal credits, credentials or private
analytics are reproduced in this report.

## Verified CI and runtime evidence

All eleven main workflow runs on the audited revision completed
successfully (two C4.5 runs). Run and job identifiers are pinned in the
JSON snapshot. The [site build and deployment](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48338709147)
log reports 282 tests run, 44/44 audited pages and metadata passes,
86/86 defined canonical IDs, 394 internal anchors, 44 statically reachable
pages, 46 sitemap entries including two technical verification pages,
zero errors and zero warnings. Browser search smoke test and deployment
job succeeded. This is built-output evidence, not proof of current public
HTTP response or indexing.

[C1](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48338708898):
eight monitored URLs, no repeated or first 404/410; five registered artist
profiles, two monitored, three outside probe scope. Do not equate this
with playback or independently verified artist identity.

[C3](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48338708924):
28/28 queries successful (25/25 Brave), 40 catalogue URLs, zero new versus
the retained baseline, four Brave matches (two owned, two platform),
zero independent or playlist candidates in this run. No verified organic
mention count is established. No individual Brave results retained.

[C4.1](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48338708664)
used prior completed C1/C2/C3 runs, all different revisions, correctly
labelled historical; no_action_required is the diagnostic classification,
not current revision health.
[C4.2](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48338708593)
dry_run_ready, zero model calls and zero proposals;
[C4.3](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48338857811)
and [C4.4](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48338954537)
no_live_proposals, zero candidates; preflight and draft jobs skipped.
No live proposal execution demonstrated or authorized.

**Open reporting discrepancy:** latest chained
[C4.5](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/48339135101)
log selected C4.1 run 48098756620 on an older revision, although
48338708664 was already completed. Both have the expected workflow path
and allowed events. The new report explicitly labels the old evidence
different_revision; the approval queue was current and empty, but the
priority P2 MusicBrainz finding was historical. The reason for selection
is not established: the connector rejected the per-workflow filtered
listing endpoint needed to reproduce the selection. Do not attribute
it to ordinary completion order without evidence. Review selection and
artifact provenance on the next normal cycle and reproduce using the
exact workflow listing; propose a bounded fix if discrepancy persists.
No automatic dispatch or retry. Issue #58 remains open; latest C3 query
succeeded, not proof of permanent recovery. G6 full same-revision
end-to-end observation remains outstanding.

## Public verification (separate from CI)

The public homepage was readable, but returned the older SoundCloud/
YouTube-only layout. Cache or deployment discrepancy remains unresolved.
A query-parameter recheck, PETA_FAB, sample signal, main/video sitemaps,
project and origin robots files were unavailable through the web reader.
This is not evidence of HTTP 404 or takedown. Five platform profile reads
were unavailable. Carbon confirmed five profile tasks in G2; actual public
backlinks are not independently verified. Repository homepage field remains
null. Public search returned existing Qobuz VIAL.4, Taiwan catalogue and
Amazon listings; no new independent mention was confirmed in the sample.
A site-scoped search returned no results; that does not prove nonindexation.
No Search Console, webmaster or platform analytics access used. Do not
copy legal composer-credit identity from public catalogue results.

## Governance verification

GitHub reports main protected, AIphaC0d collaborator permission write,
active D1-main-governance ruleset 28682801 targeting the default branch.
Rules require PR, one approving review, dismissal of stale reviews,
strict checks D1 policy/build/CodeQL Python/JavaScript-TypeScript/Actions,
and forbid branch deletion/non-fast-forward updates. Bypass actors were
not returned; legacy branch-protection endpoint returned 403. Therefore
no claim of exhaustive bypass verification. D2 v1.5 read directly:
default deny, development PR preparation permitted, approval/merge/direct
main write/bypass denied, 25 Brave requests per full run, one scheduled
inference attempt per UTC day, zero automatic retries. D3 documentation
and successful relevant gate steps inspected; current secret value,
environment restrictions, secret fallback and emergency-stop drill were
not independently verified. D3 is not a global kill switch. No permissions,
credentials, budgets or control settings changed.

## Conditional acceptance / outstanding follow-up

| ID | Owner | Acceptance evidence needed |
|---|---|---|
| G7-A | Carbon / Silicon review | Confirm latest public homepage shows five artist links without a self-referential repository link; inspect live canonical, sitemaps, origin robots and sample signal. |
| G7-B | Silicon review | Reconcile C4.5 C4.1 run selection; demonstrate fresh, correctly attributed C1/C2/C3 metrics in a normal C4.5 cycle. |
| G7-C | Carbon | Verify public backlinks where supported; GitHub About Website field still unset. |
| G7-D | Carbon | Supply verified public/embeddable video metadata for PETA_FAB film, t<0, Vestigial Mind and Qbit. VIAL.6 only after 2026-12-18 10:00 UTC and public verification. |
| G7-E | Carbon | Confirm effective server bypass policy and D3 environment controls without exporting secrets. |
| G7-F | Carbon / Silicon review | Actual indexation and independent resonance remain observations, not promises. Recheck issue #58 with evidence before closure. |

Recommendation: accept G0–G6 engineering and G7 evidence documentation
conditionally; do not mark external verification or full monitoring
closure as passed. Carbon must review this PR independently. G7 adds only
documentation and evidence snapshot, not code, authority or platform
changes. After merge verify the exact resulting revision and required
checks; do not substitute the audited revision's success for a later run.
