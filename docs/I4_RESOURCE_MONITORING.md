# I4 — Resource monitoring and forecast

Proposed for Carbon review, 13 December 2026. Base `8e4037c7a9a6b31d0c3dab5f8c38511780a2c203` (I3
merged, PR #78). Production C3 [49068683540](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/49068683540)
reported disabled/unreconciled_balance, 25 policy skips, zero Brave
attempts and 40 catalogue URLs. Historical Brave evidence retained
its 12 December 19:42:27 UTC timestamp. No actual provider-account
balance was verified.

## Human report and evidence boundaries

C4.5 now includes `brave_resources` in report.json and an I4 resource
section adjacent to the existing OpenAI key rotation section. Keep
the existing OpenAI key-expiry computation, approval queue, C1/C2/C3
diagnostics and P1 logic. P2 resource warnings have stable
`resource.brave.*` IDs in C4.5 only; no new model action, C4.1 finding
class, automated issue, PR or purchase authority. They describe resource
constraints, not signal loss. Existing reporting triggers are unchanged.

Separate these quantities:

| Quantity | Evidence |
|---|---|
| I1 historical calls | 875 reconstructed attempts, 825–827 successful, snapshot cutoff 12 December 20:45:16 UTC; not billed calls |
| Local modeled ceiling | I3 reviewed configuration, max 1,000; not provider entitlement |
| Modeled remaining at I1 cutoff | 125 under that ceiling, not a current balance |
| Actual latest C3 run | Typed attempted/confirmed/reserved counts with original run ID, timestamp and revision relation |
| Approved additional budget | Current owner-reviewed grant, or none |
| Conservative reservations | First eligible C3 run per approved daily slot, including cancellations and missing receipts |
| Period application attempts since grant | Lower/upper bounds from validated completed reports plus unmeasured reserved slots |
| Provider balance, billed calls, exhaustion date | Unknown; no billing API queried |

The default grant remains disabled. No active grant, no new Brave
authorization, no automatic month reset and no forecast of actual
provider depletion. Historical I1 estimates are shown with their own
period and cutoff and are not carried into a new month's remaining
capacity. A missing or invalid grant or incomplete history never
creates a fresh budget.

## Active grant accounting

C3 carries only bounded, typed per-day application attempt and successful
counts from the already recovered prior artifact, with the original
UTC timestamp, grant digest, run ID and slot size. C4.1 sanitizes these
fields separately from external discovery. Invalid resource evidence
does not overwrite valid unrelated catalogue evidence.

Only when a valid approved grant covers the current UTC month does
C4.5 read the bounded C3 GitHub workflow history using I3's existing
read-only history helper. This is a GET at the existing C4.5 report
time, not a new polling schedule or a Brave/billing API call. Validate
the pinned checkpoint, complete pages, unique and contiguous run
numbers. Debit the first eligible run per slot whether it failed,
was cancelled or lacks evidence. Match measured attempt records only
to the same grant, date, run ID and exact slot capacity. Missing
records yield bounds; never silently impute zero. If history fails,
reservation totals and forecast remain unavailable. Local grant
and historical evidence remain separately labeled.

Forecast baseline plus conservative reservations and remaining
approved daily slots. Display expired unclaimed slots separately,
unallocated owner-approved capacity, remaining planned calls, local
headroom after plan and next/last eligible day. Expired slots do not
become reusable; neither unused nor unallocated capacity authorizes
a new run. Forecast date relates only to the local modeled ceiling
under the approved plan, not actual Brave billing.

Resource warnings include the proposed 80% threshold on historical
or conservative usage (or projected usage), no active grant, expired
grant, unavailable or stale evidence, incomplete measured attempts,
no future approved slot and unsecured release allocation. P2 is
human review only.

## VIAL.6

11-call release slot on 18 December 2026 not before 10 UTC
(12 Helsinki), requires Carbon's explicit release verification.
Report unreserved / allocated awaiting confirmation / reserved /
expired / unknown history without treating a reservation as proof of
publication or of successful searches. I3 authorization and its
post-release gate are unchanged. No manual dispatch or spend.

## Checks and limitations

Offline tests cover disabled mode with zero history reads, cutoff and
month rollover, canceled/reserved slots, incomplete evidence ranges,
history gaps, incorrect grant/run identity, stale evidence, pending
plan, release slot and C4.5 rendering alongside key expiry. Normal
CI and Carbon review are required. No Brave requests, no additional
OpenAI requests initiated for this development, no secret or provider
settings changed. Existing C3 push remains ineligible for Brave, and
I3's disabled grant is untouched. Live approved-grant evidence and
provider billing behavior are still unverified; reporting does not
grant authority or certify server-side billing controls.
