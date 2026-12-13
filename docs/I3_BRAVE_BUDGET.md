# I3 — Deterministic Brave budget and pre-request reservation

Proposed for Carbon review, 2026-12-13. Base `a5641517429ad65071cd62d960ffdcc968997b54` (I2 merged).
I2's first production C3 run [49067471452](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/49067471452)
reported 25 policy skips, zero Brave attempts, and retained the previous
complete observation (12 December 19:42:27 UTC). I1's 875 reconstructed
attempts are not a provider billing export.

## Activation state

**Disabled.** [I3_brave_budget.json](I3_brave_budget.json) deliberately
contains no approved grant. The 1,000-request ceiling is a conservative
local planning maximum, not a verified Brave account entitlement.
No automatic activation or month rollover. No change to provider billing,
permissions, purchase authority, auto-reload or the D2 constitution.
Carbon must reconcile the current billing period, no-extra-spend settings,
all other users of the account and historical calls before approving a
specific additional integer allocation through a separate reviewed PR.
Do not place actual private billing details, tokens or account identifiers
in the public grant; record only the authorized conservative limit.

## Allocation contract

An approved grant requires owner AIphaD0c, explicit UTC calendar month,
approval timestamp, a conservative baseline debit, an additional ceiling,
three affirmative reconciliation attestations, a pinned C3 run ID/number/
SHA/creation timestamp, and bounded daily slots. All slot limits are
integers 1–25. The sum of all allocations cannot exceed either the owner
additional ceiling or 1,000 minus the baseline. December cannot use a
baseline below 875 or a checkpoint before I2's C3 run number 70.
Slots cannot start before approval. No unused capacity is automatically
redistributed, refunded, or renewed. Any replacement grant requires fresh
owner reconciliation including earlier reservations and other usage; do
not revise an existing grant to bypass a consumed daily slot.

I3 uses the existing serialized main-branch C3 workflow. Fetch complete
bounded pages of the fixed C3 workflow history from the pinned checkpoint,
validate total, unique IDs/numbers, exact workflow and contiguous run
numbers. Missing checkpoint, gap, truncation, changed pagination,
unverified current run or rerun blocks requests. The first eligible run
number for each UTC slot consumes its allocation even if cancelled,
failed or missing an observation artifact. A second run cannot claim
that day's slot. Delayed runs crossing UTC midnight are not eligible.
A deleted run number in the verified range blocks the ledger.

The current run must be the first attempt on the exact main checkout.
Push and PR never receive a Brave slot; scheduled runs are eligible only
for their approved date. The ordinary cron remains 04:20 UTC. The special
18 December slot is exactly 11 requests and requires an owner-initiated
workflow_dispatch after 10:00 UTC, with explicit release_verified input.
This is a future optional operation by Carbon, not an automatic dispatch,
and does not prove publication. The 04:20 scheduled run on that date
cannot consume the release slot.

## Durable reservation and execution

Prepare a run-bound reservation with the public grant digest, date,
period, run identity, reserved count, prior debit, allocation totals
and expiration. Upload the immutable reservation artifact before the
provider-capable collection step. D1 checks the exact ordering, artifact
path and conditional key expression; D3 remains immediately before
collection. No Brave key is passed unless upload produced a receipt ID.
The collector retrieves receipt metadata and the ZIP via the fixed
GitHub GET endpoints, checks exact current run identity, grant digest,
timestamp, expiry, slot, cap and identical reservation bytes. A local
exclusive claim prevents same-job reentry. Missing/failed receipt means
zero Brave calls; independent catalogue queries still run subject to D3.
No Brave credential is passed to the GitHub CLI. A request is counted
before invocation, never refunded, limited to the approved count and
expiration; redirects and explicit retries are disabled. I3 conservatively
stops on the first failed Brave invocation; I5 will refine error
classification and reporting. Transport-level/provider billing may differ.

Deduplicate exact query parameters and keep separate languages.
Budgeted prefix starts with three broad queries, then rotating tracks;
18 Dec requires exactly eight distinct VIAL.6 targets after that prefix,
else skip. 19–25 Dec prioritizes rotating VIAL.6 tracks. Smaller budgets
intentionally reduce ordinary track/language coverage. C3 reports reserved,
attempted and skipped counts and policy/budget states; current sample
counts are not full-plan coverage. C4.1/C4.5 display historical aggregates
with their original timestamp and distinguish partial or unmeasured
Brave observations from provider failure. C4.2 receives only typed
sanitized counters; no new model actions. I4 will surface period-wide
budget, forecast and owner-attested versus estimated usage separately.

## Illustrative allocation, not active configuration

If a fresh reconciliation confirms at least 125 additional requests and
no newer usage, the I1 example allocates 4/day on 13–17 Dec, 11 after
verified release on 18 Dec, 6/day on 19–25 Dec, 4/day on 26–31 Dec: 97
allocated, 28 unallocated. Dates whose eligible run has passed cannot
be recovered. Recalculate before approval. A normal 31-day month with
25/day allocates 775; no automatic renewal. The local ceiling cannot
guarantee zero provider charges if account settings, other clients,
provider prices or billing differ. Confirm a provider-side no-spend
limit independently, and do not rerun pre-I2/pre-guard historical jobs.
Trusted GitHub metadata, protected reviewed code and owner-controlled
history are assumptions; malicious administrator deletion or bypass,
external consumers, compromised credentials, and provider metering
are outside this local control. No server-wide billing guarantee.

## Acceptance

Offline regression cases cover disabled grant, integer/month cap,
missing/incomplete/duplicate run history, canceled first run, duplicate
day, rerun, release time and owner confirmation, wrong/absent receipt,
exact ZIP bytes, one claim, expiration, capped calls, first failure and
partial reporting. D1 retains existing policy restrictions and adds
a stricter C3 reservation-step contract. CI runs on PR without live
provider requests. Check actual production preflight and C3 report after
Carbon merge; with the disabled grant the expected result remains zero
Brave attempts. Live receipt behavior is not verified until an approved
grant and eligible real run. I4/I5 remain separate review stages.
