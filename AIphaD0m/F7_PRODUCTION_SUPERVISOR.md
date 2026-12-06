# F7 — Local production supervisor

The owner-host supervisor checks local STOP first, then D2, the plan-bound RUN
lease and the production verifier. It uses a private, locked state directory
and records a durable per-job claim before invoking a host-supplied backend.
The backend command comes from trusted host wiring. Signed payloads contain
data and no command. The supervisor polls STOP, lease, deadlines and
revocation, and terminates the child process group on failure or cancellation.

Use scripts/check_production_supervisor.py with the existing verifier config
directory to exercise the actual refusal path. This diagnostic supplies no
backend or runnable request. The current D2 manifest denies dispatch.

## Stage-bound RUN leases

The owner-only control record supports RUN for E4 and an authorized
continuation through E5 and E6. It has exactly mode, plan_sha256, stage,
job_id, stage_sha256,
stage_approval_sha256 and expires_at (UTC epoch seconds). The hashes are
of the exact signed plan payload, stage payload and detached approval
document respectively. The stage signature is verified independently.
The requested stage, job and approval must match before the runner is
accessed. The lease must leave time for the signed E4 budget and expires
no later than the stage approval.

A plan-wide RUN record is rejected as STOP. An E4 lease cannot dispatch
E5. For E5, supply the original plan bytes through the owner-host prior_plan
argument and the same Carbon day grant as both approval inputs. Continue
under strictly reviewed D2.5, with a matching E4 receipt and first-run
claim. E6 requires its own RUN lease, the same grant and the journaled E5
receipt. It supplies no prior_plan. Do not write RUN or change STOP from
the diagnostic.

## Driver and journal

The supervisor obtains stage order, cycle deadline and predecessor receipt
from its owner-only journal. Callers submit the signed plan and stage
bundles. A running stage found after restart is quarantined. No missing or
substituted predecessor is accepted. A failed stage retains its durable
claim and must not be retried under the same job ID.

The driver requires an owner-only production-toolchain.json record with
schema_version, runner (absolute path), and runner_sha256. Bind the exact
toolchain record digest into the reviewed verifier context and signed plan.
The pinned runner consumes a single JSON request on standard input containing
stage, plan_bundle_hex and stage_bundle_hex. Bundle arrays contain payload,
approval and detached signature in order. The runner must return one bounded
JSON receipt on standard output with schema_version, stage, job_id and
result_sha256. The supervisor binds the receipt to the exact stage and
journals its digest. The runner is responsible for hashing the stage result.

Before enabling dispatch, review and provision the actual isolated runner,
independent OS quotas and crash cleanup, the asset and output storage
boundary, and D2 activation. Process group cleanup covers descendants that
stay in the group. The approved runner is responsible for external
containment. STOP is checked before any production toolchain access.
