# I2 — Brave efficiency and fail-closed transition

Proposed for Carbon review, 2026-12-13. Base `7db75e4035c6847a2fce454c3165fdc870f477a5` (I1 merged,
PR #76). I1 reconstructed 875 application attempts, 825–827 successful
Brave queries; provider-billed charge and account balance remain unknown.
No current owner-approved reconciled reservation exists.

## Execution

- Existing C3 push, schedule and manual events continue the existing
  three non-Brave catalogue queries (Apple FI/US, MusicBrainz), subject
  to the unchanged D3 gate. PR validation remains strictly offline.
- **All Brave execution is temporarily suspended until a separately
  reviewed I3 reservation guard is available.** Push has reason
  push_catalog_only; other events awaiting_budget_guard. No runtime
  flag, key, manual event or rerun can enable Brave in this implementation.
  The workflow no longer injects the Brave credential; the configured
  secret is neither accessed nor changed. The script's callable Brave
  adapter remains for mocked unit tests and subsequent reviewed I3 work,
  but the collect path cannot reach it. No change to schedules or policy.
- The current day rotation remains a *planned* set of up to 25 entries.
  Exact endpoint and actual request parameter identity deduplicates
  identical queries, preserving distinct languages. No search strings,
  hashes or results are added to artifacts by the deduplicator. In I2
  all plan entries are skipped; duplicate counts describe plan efficiency,
  not measured savings from live deduplication. Re-enable only the unique
  authorized subset through I3, never through an unguarded scheduled run.
- I3 must ensure one eligible daily reservation, no duplicate execution
  on rerun/manual dispatch and no automatic reset on missing history.
  Release-aware budget planning must prioritize the eight VIAL.6 titles
  and three broad queries after verified public release (18 Dec 10 UTC,
  12 Helsinki). The existing 04:20 UTC schedule is before the release;
  no unsanctioned additional run or schedule change in I2.

## Evidence contract

C3 schema 2 retains its existing numeric aggregate fields as compatibility
placeholders (zero when policy-paused), but emits an explicit
brave_execution state with reason, planned/unique/duplicate/attempt counts.
Every skipped entry is labeled skipped_policy. C4.1 validates the complete
pause contract and does not create an outage or configuration finding
for intentional skips; existing provider failures still use existing
rules. C4.1 and C4.5 display current Brave matches/candidates as unmeasured,
not zero, and retain the original date and aggregate counts of the last
complete Brave observation recovered from the previous artifact. Previous
partial, invalid, missing or future observations cannot seed this history.
Repeated catalogue-only runs carry a validated earlier aggregate without
refreshing its timestamp; no individual Brave results retained. This is
historical artifact evidence, not fresh provider/billing verification.
If artifact recovery fails, report historical evidence unavailable.
The model input omits current match/candidate counts in a paused run,
and includes explicit typed skipped counts; no new finding IDs, model
actions, paid calls or approval privileges. C4.5 uses the existing
shared typed projection, with no new API requests.

## Acceptance

- Offline regression tests for no network in PR mode, zero Brave calls
  with a supplied key across push/schedule/manual/unknown events, three
  existing independent catalogue requests, exact parameter deduplication,
  historical timestamp retention and malformed evidence rejection.
- C4.1 and C4.2 regression tests: pause is not provider outage or current
  zero candidate count; no new model action. C4.5 uses shared rendering.
- Normal D1, build, CodeQL and C3 offline PR checks must pass. Verify the
  actual merge-triggered C3 log reports 25 skipped_policy and zero
  attempts, no Brave credential in the collection step, and no fabricated
  current discovery. Existing already queued/running jobs on older
  revisions are outside this source change; Carbon should inspect them.
- No new Brave API calls made to prepare this PR; no credits purchased,
  auto-top-up or provider settings changed. No manual dispatch, direct
  main write, self-approval or merge. I3 is required to resume Brave.

The conservative temporary loss of fresh Brave observations is deliberate,
not a provider outage. It protects the remaining release-period capacity.
C1, C2 and the independent non-Brave sources remain under their existing
controls. Ordinary live Brave observation cannot resume before I3.
