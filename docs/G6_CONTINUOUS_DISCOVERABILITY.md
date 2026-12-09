# G6 — Continuous Discoverability Monitoring

Proposed for Carbon review, 2026-12-09.
Base `1ae9964a67b8686ab3e42290ad0cd4642bab328f` (merged G5, PR #65).

## Existing pipeline, extended evidence

- C1 reports registered artist profiles, actually monitored profiles and
  profiles outside the current probe scope. No new targets or network probes.
  Unregistered/ unmonitored does not mean missing. Existing repeated 404/410
  rules and issue policy are unchanged.
- C2 already emits G5 graph counters. C4.1 now validates the optional graph
  state, counts and consistency with C2 errors and page coverage. Legacy
  reports retain legacy coverage but do not claim a G5 pass.
- C3 adds aggregate counts of owned, platform, independent-candidate and
  playlist-candidate URLs from the existing transient Brave result set.
  Categories may overlap. The existing candidate union and catalog ledger
  remain unchanged; no individual Brave URLs, hashes or snippets retained.
  No new query, retry, credential, provider, or external data source.
- C4.1 attaches a typed G6 evidence projection using existing run ID,
  revision, timestamps, workflow conclusion and normalized metrics.
  C4.5 independently reconstructs the projection from the existing C4.1
  report, not from unvalidated free text. No extra GitHub API calls.
  It also labels revision relations for C4 stages and priority evidence.

The reference revision is the main checkout SHA from the existing Actions
environment, not a live remote-main lookup. Reports on other revisions are
historical evidence, not proof of current health or corruption. C1/C3
older than 48 hours are stale; C2 is event-driven and age alone is not a
failure. A failed workflow may contain useful audit evidence but is never
reported as healthy. Missing/invalid/stale data has no invented counters.
Legacy optional G6 fields are explicitly partial. Actual indexation,
live crawler policy, playback, audience and verified organic resonance
are not measured by this pipeline. A zero candidate count is not proof
of absence; inspect provider/query coverage.

## Authority and compatibility

C1/C2 schema_version 1, C3 schema_version 2 and C4.1/C4.5 schema_version 1
remain unchanged. Existing fields and C4.2/C4.3 proposal sanitization and
digest logic are unchanged. Existing finding classes and permitted actions
are unchanged. Invalid new evidence is rejected by the existing C4.1
invalid-report path; genuine C2 errors retain existing P1 handling.
G6 introduces no new actionable proposal class. The human projection
does not authorize mutation; C4.4 approval, preflight and current-main
checks remain authoritative. No change to STOP, policy, budget or key
expiry estimation. No new workflow or schedule; normal existing triggers
on PR/merge can run as before.

## Verification

Run the existing full unit suite and build/CodeQL/D1 checks. New regressions
cover profile accounting, classified URL counts without retention,
legacy and malformed graph evidence, failed workflows, revision relation
and missing C4.5 data. Inspect actual post-merge C1/C2/C3 and C4.1/C4.5
reports as they become available through existing triggers, keeping
run IDs and revisions. A green workflow alone is not system health.
Carbon reviews and merges independently; no external write or manual
dispatch is part of this proposal.
