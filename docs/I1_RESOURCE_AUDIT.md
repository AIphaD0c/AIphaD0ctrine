# I1 — Brave resource audit and I2–I5 design gates

Observed 13 December 2026. Audited revision `c0e5ef18feb621e21b3fcd680f5bd6e726003b53`.
[Structured run evidence](I1_resource_audit.json). This is a read-only
historical audit and a documentation PR, not a budget configuration.
Carbon review required. No Brave API request, dispatch, retry, purchase,
auto-reload, secret read, provider setting change or production-code change
performed for I1.

## Evidence scope and reconstruction

All nine pages of the December repository run listing returned 805 unique
runs (latest listed creation 12 Dec 20:45:16 UTC), including 68 C3 runs,
all attempt 1. Inspected jobs for all 68; the 32 PR observe jobs were
skipped and their offline tests succeeded. All 36 main observe jobs
completed and retained evidence; their sanitized logs were read. Artifact
listing for c3-external-observations also returned 36. This is repository
C3 coverage within the retrieved snapshot, not an account billing export,
all possible external users of the key, or a statement about deleted runs.
Use the run/job IDs to reproduce the audit.

The current C3 workflow runs live observations on main schedule, push
matching path filters, or manual dispatch. The offline validation job does
not call Brave. Current query plan: three broad searches, 17 rotating
track searches, five rotating language searches = 25. Three additional
non-Brave queries are Apple FI, Apple US and MusicBrainz. One invocation
of brave() calls get_json() and urlopen(); there are no explicit retries.
Count logical application-level requests/attempts, not low-level
transport requests or provider-billed transactions. D2 v1.5 limits a
full run to 25, but does not impose a month-wide cap.

| Trigger | Live job runs | Brave application attempts | Confirmed successful (minimum) |
|---|---:|---:|---:|
| Main push | 26 | 625 | 575 |
| Schedule | 9 | 225 | 225 |
| Manual | 1 | 25 | 25 |
| PR | 32 offline only | 0 | 0 |
| Total | 36 live + 32 offline | 875 | 825 |

- Dec 2 [46827458271](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/46827458271):
  11 not_configured plan entries, zero Brave requests. Historical plan
  was three broad + eight tracks.
- Dec 3 [47035685028](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/47035685028):
  old aggregate report has two ok and 26 unavailable across 28 total;
  pinned code uses a configured 25-query Brave plan and three non-Brave
  queries. Infer 25 application attempts, 0–2 successful Brave calls;
  exact provider outcome unavailable.
- Dec 3 [47036449347](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/47036449347):
  25 unavailable Brave entries with HTTP 422 SUBSCRIPTION_TOKEN_INVALID.
  A terminal credential error did not stop subsequent planned requests.
- The other 33 observe logs each report 25 Brave ok; hence 825 confirmed
  successful minimum, at most 827 including the legacy ambiguity.
  875 application attempts, including the 50 early attempted calls.
  Not_configured is not an attempted or billed request.

## Driver of resource consumption

33 successful full runs occurred on ten UTC dates. Relative to one
successful full run per observed date there were 23 extra full runs
(575 requests). Successful push runs account for 575/825, 69.7%.
The seven December 7 push runs plus one schedule produced 200 successful
requests, and December 9 produced 150. The day-based rotation repeats
the plan for unchanged catalogue inputs; exact historical parameter
identity for every run was not reconstructed. Some push-triggered source
changes may justify a refreshed catalogue check but not a full Brave
query batch. Current code already throttles starts and has zero explicit
automatic retries; do not mislabel repeated full runs as HTTP retries.

## Pricing, model and uncertainty

Public Search plan pricing checked 13 Dec:
https://api-dashboard.search.brave.com/documentation/pricing
($5/1,000 requests, $5 recurring monthly credits).
https://api-dashboard.search.brave.com/documentation/resources/help-feedback
describes different prepaid/postpaid behavior and dashboard usage limits.
No authenticated account usage, credits, reset time, other consumers,
taxes, billing of errors or auto-reload status checked.
Do not equate $5 monthly credits with a verified account-wide cap.

If 1,000 is used as a planning ceiling, conservatively debit all 875
observed attempts: 125 remain ($4.375 modeled consumption). If only
825 confirmed successful requests count, the model leaves 175
($4.125); the legacy run could reduce this by two. Neither is actual
provider balance. Reconcile against current dashboard/owner-attested
aggregate balance and any additional runs before using either.
At 25/day the conservative remaining amount permits five full runs;
starting 13 Dec, this can leave no capacity for the 18 Dec release.
A schedule-only ordinary month would use at most 775 full-plan calls
in 31 days, before any other consumers, failures or paid activity.

## Proposed I2–I5 acceptance contracts (not implemented)

I2 Efficiency: retain offline PR validation. Separate non-Brave catalogue
refresh on push from a full Brave scheduled observation. Gate/manual
recheck must be explicitly scoped, nonduplicative and budget checked.
Deterministically select daily plan and deduplicate exact normalized
endpoint/query/language/country parameters within the permitted plan;
do not cache or persist Brave result content. Distinguish intentional
skips from outage in C3/C4.1/C4.5; latest catalogue-only run must not erase
last valid dated Brave evidence or present stale results as current.
Respect D2's 25-call limit and D3 STOP. Include release-aware plan with
correct UTC timing: 18 Dec 10:00 UTC (12 Helsinki) is after the ordinary
04:20 UTC schedule; no extra unbudgeted release-day batch.

I3 Budget: fail closed on unknown/incomplete usage history or missing
authorization. Use integer request reservations before any network call,
count interrupted/canceled attempts conservatively, serialize eligible
main execution, validate month/date and run/attempt identity, and
reconcile retained accounting vs provider usage. Account for other
consumers via owner-confirmed remaining cap; no new API credential or
billing authority. Artifact-only post-run counters are insufficient:
demonstrate durable pre-request accounting, complete pagination, race
and cancellation behavior in offline tests. No automated direct main
writes. Carbon verifies provider-side limits, plan and reload disabled
without exposing private account data. Never assume a reset when the
account billing period is unknown. A missing or malformed reservation
must not silently permit a fresh budget. No new spend.

Illustrative December plan, only if a fresh reconciled lower budget
confirms at least 125 requests available at start of 13 Dec:
4/day 13–17 (20), 11 on 18 Dec after verified public release (3 broad +
8 VIAL.6 titles), 6/day 19–25 (42), 4/day 26–31 (24). Total 97, leaving
28 modeled reserve. Recalculate for additional runs and lower account
balance, preserve release priority. Do not promise actual indexation or
dispatch a run solely because date elapsed. This is a planning example,
not an approved runtime quota or a claim that the release is available.

I4 Monitoring: typed C3 and C4.5 attempted/reserved/confirmed counts,
period, evidence timestamp, source and uncertainty, planned remaining
budget and forecast. Separate modeled consumption from provider balance
or owner attestation; do not present unknown as zero or stale as current.
P2 resource warning at forecast insufficiency / proposed 80% threshold;
actual loss of Brave coverage separately reported. Preserve existing
OpenAI key expiry and P1 logic. No new polling or paid request for balance.

I5 Resilience: classify terminal token/credit/quota errors and stop
remaining Brave batch without automatic retries. Ambiguous rate limiting
must not be treated as proven account depletion. Record skipped_budget,
skipped_policy or provider_unavailable explicitly (schema/consumer tests
required); C1, C2, Apple and MusicBrainz continue independently within
existing controls. No manufactured zero organic results, no fallback
paid provider, no automatic top-up, no changed authority. Test
cancellation, exhausted/missing budget, stale evidence, malformed
reports and recovery under Carbon approval.

The next development PR must be reviewed before production activation.
Because every C3 code/workflow change can currently trigger a live push
after merge, coordinate I2/I3/I5 rollout so the first post-merge run
cannot consume an unreserved full batch. No manual dispatch as a test.
