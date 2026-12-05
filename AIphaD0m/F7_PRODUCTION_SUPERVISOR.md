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

The production backend and trusted journal integration remain separate.
Before enabling dispatch, review the isolated runner, immutable stage input
handoff, independently enforced quotas and crash cleanup, authenticated
journal and predecessor evidence, and explicit D2 activation. Process group
cleanup does not cover escaped descendants or failure of the supervisor
itself. Job claims are intentionally retained on failure and reuse is denied.
