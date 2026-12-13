# I5 — Brave resilience and controlled recovery

Proposed for Carbon review, 13 December 2026. Base
`243691f5bd88b252ea4437ba17550382baa45104` (I4 merged, PR #79).

I4 production C3 [49070050936](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/49070050936)
completed with three successful non-Brave queries, 25 policy skips and
zero Brave attempts. I4 C4.5 [49070050919](https://github.com/AIphaD0c/AIphaD0ctrine/actions/runs/49070050919)
rendered the historical 875-attempt audit, disabled grant, unsecured
release reservation and unchanged OpenAI expiry. That report used older
C3 evidence (explicitly marked different revision); it was not a
same-revision I4 end-to-end verification.

## Failure behavior

Keep I3's debit-before-request, no redirects and zero automatic
retries. C1, C2, Apple FI/US and MusicBrainz remain independent.
No fallback to another paid provider. The first failed Brave request
stops that batch; unattempted entries remain explicit policy skips.
A missing credential, expired reservation, invalid release catalogue
or incomplete reserved sample does not count as a successful slot.

I5 classifies the existing sanitized error evidence:

| Evidence | Class |
|---|---|
| HTTP 402 | capacity_or_billing_restricted |
| QUOTA_LIMITED | quota_limited |
| Invalid/inactive/missing token, HTTP 401/403 | credential_rejected |
| RATE_LIMITED / other HTTP 429 | rate_limited |
| HTTP 5xx / INTERNAL | service_unavailable |
| Timeout/network exception | network_unavailable |
| Validation or other rejected HTTP request | request_rejected |
| Parse/shape error | invalid_response |
| Other failure | unexpected_failure |

Neither 402, QUOTA_LIMITED nor generic 429 establishes actual
prepaid balance or provider billing policy. No raw error body,
credentials, snippets, or provider result content is retained.
All failed or unverified reserved slots are conservatively latched,
including transient errors; this is intentional to avoid repeated
requests while resources are scarce.

## Cross-run circuit

I3 first authorizes the daily integer slot from complete pinned
GitHub history. Before it creates a reservation, I5 verifies the
latest prior committed slot in that exact grant. The prior slot must
be the first eligible run on its UTC day, completed successfully on
attempt 1, and its own run-scoped observation artifact must prove:

- matching grant digest, run ID, slot day, period and reservation;
- complete typed plan, all permitted unique requests successful,
  only deduplication/budget skips, no failed requests;
- a healthy I5 record with the exact preceding committed slot ID,
  or first-slot proof if there was none.

The previous slot link is checked against the history on each
subsequent eligible run. This chained evidence avoids re-reading every
historical artifact on each day. Old pre-I5, missing, expired,
malformed, canceled, rerun or unverified evidence closes the gate.
No latest-report fallback can authorize a run. A blocked or canceled
eligible slot remains conservatively charged under I3. Subsequent
slots cannot silently clear the latch. A temporary GitHub outage can
therefore conservatively require human recovery.

The ready circuit result is part of the durable reservation receipt;
claim validates it together with the existing I3 receipt and budget.
No request without a valid receipt and D3 approval. The disabled
grant is unchanged and causes no new history/artifact GET for I5.
Normal push and PR cannot activate Brave. C4.5, for an active current
grant only, reuses its I4 bounded history to check the latest exact
slot (a small run-scoped GitHub GET and artifact read, not a provider
poll). Pending current-day slots are shown as pending, not an outage.

## Recovery

There is no timer, retry, date rollover, automatic top-up or automatic
reset. Carbon investigates the cause, verifies provider constraints
and actual remaining allowance, and reconciles every old reservation
(including failures and uncertain/canceled runs) plus other usage.
Recovery requires a separately reviewed new approved grant, a fresh
checkpoint at or after the last affected run and a conservative
baseline covering previous debits. Slots must be on UTC days strictly
after the checkpoint date; no automatic reuse of its day. The existing
1,000 local ceiling and daily maximum 25 remain. The first new slot
can then be evaluated normally; a changed file alone is not proof
of restored service. Server-side owner approval and trusted protected
GitHub history/code are assumptions, not cryptographic proof of
provider billing or owner identity. Historical pre-I5 runs must not
be manually rerun to circumvent the guard.

## Reporting

C3 emits closed-vocabulary current circuit state and same-grant
dated last latch. C4.1 validates it as resource evidence independently
of catalogue observations. C4.5 shows latest slot and historical cause,
a stable P2 resource.brave.circuit_latched when the current grant's
last committed slot is unverified or failed, and release circuit
readiness separately from allocated capacity. No new autonomous
LLM action, PR, issue class, API purchase, or P1 health claim.
The existing provider-coverage findings remain for actual failures,
not later intentional skips. Existing changed-event reporting can
deduplicate the stable P2 ID; no new notification scheduler.
An allocated release slot does not imply authorization, public
release or successful observation.

Offline regression tests cover failure classes, first slot, exact
predecessor, malformed artifact, cancellation, rerun, chain mismatch,
no calls without permit, retained latch, recovery-day restriction
and pending-versus-latched reporting. Normal CI and Carbon review
required; after merge verify actual disabled-grant C3/C4.5.
No new Brave calls, paid fallback, credits, permissions, schedules,
D2 changes or provider-account settings in this development.
Active-grant receipt/circuit behavior and provider balance are not
yet verified in production. I5 does not activate the release budget.
