# E7 — Bounded Production Cycle v0.1

Synthetic, offline development fixture only. This is a staged orchestrator,
not an unattended production service. D2 local_worker stays empty and the
Constitution and canonical catalogue are unchanged. No real Carbon key,
Mac installation, network intake, production assets, export or publication
authority is created.

## Why the stage approvals remain separate

E4 produces a receipt and frame manifest whose exact digests are not known
before rendering. E5 produces a MOV and a receipt whose exact digest is not
known before assembly. E3's exact-byte approval cannot be replaced by an
unsigned future receipt or a broad preauthorization. E7 therefore adds a
separately signed, bounded cycle plan but preserves the independent exact
E4, E5 and E6 signatures. The orchestrator deterministically prepares the
next job from the signed plan and measured predecessor receipt; a trusted
local owner interface must obtain Carbon's fresh signature on those exact
bytes. No signing function, private key, automatic signing callback, or
delegated approval token is present in the worker.

The first version consequently automates stage selection, evidence linkage,
budgeting and the acceptance decision, but NOT unattended end-to-end
authorization. A test harness can sign each stage using ephemeral test keys;
that is not production Carbon authorization. Any future single-approval
delegation must be separately reviewed and implemented without bypassing D2.

## Cycle contract

A strict UTF-8 JSON object (max 4096 bytes) contains exactly schema_version
(integer 1), cycle_id (32 lowercase hex), operation fixture.production_cycle,
worker_id, policy_sha256, build_sha256, context_sha256, parameters, stages,
and limits. Parameters are width, height, frames and fps. Use one of
320x180, 640x360, 1280x720, 1–120 frames and 24 fps.

Stages are exactly E4, E5, E6 in order, each with a unique job_id distinct
from the cycle ID, integer timeout_ms (1–600000), scratch_bytes and
output_bytes. E4/E5 output is at most 1 GiB per stage and must fit its
scratch allocation; E6 output_bytes is the reserved sentinel zero because
its private reports have their own bounded format. E4/E5 scratch ceilings
are individually 5 GiB; E6 is 2 GiB. The signed cycle-wide scratch ceiling
is at most 5 GiB and the sum of stage scratch allocations must fit it.
The cycle-wide timeout is at most 1800000 ms, and the sum of stage
timeouts must fit. Limits include network deny, provider_spend and retries
integer zero. No arbitrary path, script, command, tool option or asset
reference is accepted.

The independently pinned context comprises consistent E4/E5/E6 trusted
contexts (same worker, owner public key, policy and revocation snapshots;
same FFmpeg/FFprobe installation for E5/E6), plus E7's measured build digest.
The context hash commits to worker, owner key ID, policy and stage/cycle
source build and executable digests. The E7 build hashes production_cycle.py,
quality_gate.py, media_pipeline.py, blender_preview.py, preview_scene.py,
job_protocol.py and fixture_worker.py, in that order, with domain prefix
AIphaD0m/E7/source-build/v1 followed by a zero byte and binary SHA-256
digests. These are source measurements, not OS or runtime attestation.

The detached Ed25519 approval uses E3's approval fields with kind
cycle-approval, issuer AIphaD0c and job_sha256 equal to the exact plan byte
digest. Signing domain: AIphaD0m/E7/cycle-approval/v1 followed by a single
zero byte and the exact approval bytes. The maximum lease is 30 minutes;
the cycle timeout must fit before expiry at admission. Each child approval
must be current, issued no earlier than the cycle approval and expire no
later than both the original cycle approval and the actual cycle deadline.
Revoked key/plan/job digests deny verification. Context and source code
must be trusted and independently provisioned.

## Manual test API and state machine

The Python test API is deliberately not exposed as a CLI, network endpoint,
daemon or unattended scheduler.

1. prepare_next(root, plan_bytes, approval_bytes, signature, context)
   verifies and claims the cycle and returns the canonical compact JSON
   bytes for the next stage. Repeated preparation does not extend its
   deadline or append unlimited events.
2. Carbon's independent trusted interface reviews and signs those exact
   stage bytes using the stage's original E4/E5/E6 approval protocol.
   The stage expiry must fit the cycle deadline recorded in the journal
   (deadline_ms, UTC epoch milliseconds).
3. advance(root, plan_bytes, approval_bytes, signature, context,
   job_bytes, stage_approval_bytes, stage_signature) accepts only the exact
   derived next job, rechecks its approval and calls the existing adapter.
   It verifies the durable terminal stage receipt against the returned
   result, signed job/approval digests and stage identity.
4. Repeat for the next stage only if the previous stage succeeded.

AWAITING_E4 -> IN_FLIGHT -> AWAITING_E5 -> IN_FLIGHT -> AWAITING_E6 ->
IN_FLIGHT -> REVIEW_READY / REVIEW_REQUIRED. Any failed, stopped, expired
or invalidated claimed cycle becomes QUARANTINED. No automatic retry.
Invalid stage approval before dispatch is rejected without advancing.
A completed or quarantined cycle cannot be restarted; use new IDs and
a fresh explicit approval for a new cycle.

The E5 proposal binds the exact E4 receipt digest and PNG manifest hash.
The E6 proposal binds the exact E5 receipt digest. Every prior receipt is
re-read before the next stage; final reporting rechecks E6 report and text
summary digests, its source bindings, and the MOV/WAV/XML hashes. Final
decision preserves E6 REVIEW_READY or REVIEW_REQUIRED. All results retain
publication_authorized=false and require artistic review. No result file
is moved or released.

## Shared resources, stop and recovery

A private cycle.lock excludes concurrent E7 advancement per fixture root.
Only one pending cycle may exist at a time. Existing E2 locks still guard
each adapter invocation; the E7 lock is not a global lock against standalone
E2–E6 test calls, which must not be interleaved by the trusted operator.
The per-root E2 job journal prevents reusing any claimed stage ID.
The cycle journal is atomic, records IDs, signatures' digests, deadlines,
transitions, completed stage receipt hashes and final decision. A new stage
cannot proceed on an interrupted IN_FLIGHT journal: the next invocation
latches manual recovery and STOP, quarantines the old cycle, and refuses
to relaunch. No PID from a journal is trusted.

A cycle is bound to the exact local RUN lease's file identity and
timestamps. STOP or replacement/refresh of RUN invalidates it even if
STOP and RUN both occurred between stage calls. A new cycle needs a new
approval. The adapters check their own STOP, timeout and expiry during
execution; E7 checks the lease and time before and after each adapter.
STOP pulses faster than child polling can be missed during a child, but
a replaced lease prevents E7 acceptance. The cycle deadline includes
time spent waiting for stage signatures; no automatic extension.
Absolute wall-clock checks detect rollback relative to recorded checkpoints,
not arbitrary clock tampering. Child monotonic deadlines and signed
expiry remain independent.

Aggregate scratch is bounded by the signed sum of stage limits and
measured retained stage directories at boundaries; adapter polling
checks per-stage limits during execution. These are cooperative checks,
not kernel quotas, and exclude other root files and OS caches. Hard
limits, OS egress isolation, memory control, independently provisioned
identities, external crash supervision and journal anti-rollback remain
unimplemented. Same-UID hostile code and mutable trusted executables are
outside this fixture trust model.

## Verification and activation prerequisites

The existing D1 policy job and site unit suite run
tests/test_e7_production_cycle.py. Integration tests exercise actual
E4/E5/E6 adapter logic, ephemeral signatures, and generated synthetic
frames/PCM with Blender/FFmpeg/FFprobe process doubles. A real bounded
Python child tests STOP during an active stage. No additional dependency
or executable installation is introduced.

From a trusted approved checkout with existing dependencies:

```sh
python3 -m unittest discover -s tests -p test_e7_production_cycle.py -v
```

This closes the initial E-stage synthetic orchestration development scope,
not production activation. Before enabling actual worker operations:
complete local Blender/FFmpeg/FCP smoke and end-to-end validation, D3.2
backup/restore exercise, separate owner and restricted worker identities,
owner key custody, OS network and filesystem isolation, hard resource
limits, crash supervision, rights registry and a separate Carbon-reviewed
D2 capability extension. Neither this PR nor a GitHub RUN value enables
local production. Keep the existing independent GitHub D3 stop gate.
