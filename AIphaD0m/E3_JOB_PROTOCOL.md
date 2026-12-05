# E3 — Job & Approval Protocol v0.1

Proposed for Carbon review. Synthetic fixture validation only. The D2
Constitution and policy manifest are unchanged; local_worker remains empty.
E3 does not install a worker, provision credentials, permit a renderer, add
remote intake, or authorize any production task. E2 host isolation and D3.2
backup/restore remain outstanding.

## Trust boundary

AIphaC0d proposes exact UTF-8 JSON bytes. A trusted local Carbon interface
will eventually review those exact bytes and sign a detached approval using a
private Ed25519 key held outside GitHub, Silicon and the worker. E3 implements
only verification with a pinned raw 32-byte public key, not key management,
an approval UI or a signer. Tests generate ephemeral keys in memory. No real
key or approval is created or persisted by this change.

TrustedFixtureContext must come from an independently trusted local caller:
worker ID, approved build SHA-256, policy SHA-256, owner public key and
immutable snapshots of revoked key IDs and job digests. It is not constructed
from job data. The key ID is SHA-256 of the raw public key. An issuer string
alone grants nothing. Key rotation and revocation-list distribution require
future authenticated owner controls; the local STOP latch is the independent
live stop mechanism in the fixture tests.

The fixture build digest is SHA-256 of the domain prefix
AIphaD0m/E3/source-build/v1 followed by a zero byte and the two binary SHA-256
digests (job_protocol.py, fixture_worker.py), in that order. The verifier
compares this measurement against the independently pinned context. It binds
these source files, not the running interpreter, dependencies or host; the
checkout must already be trusted and immutable. Policy digest is an
independently pinned expectation of the reviewed policy bytes; the verifier
does not remotely fetch or independently authenticate the policy file.

## Closed job contract

A job is one UTF-8 JSON object, at most 4096 bytes. No duplicate keys,
non-finite numbers, unknown fields, missing fields or type coercion. Integers
must actually be JSON integers, not booleans. The only supported operation is
fixture.sleep, which passes one bounded integer to E2's constant synthetic
Python sleep process. The job document has exactly these fields:

| Field | Rule |
|---|---|
| schema_version | Integer 1 |
| job_id | 32 lowercase hexadecimal characters |
| operation | fixture.sleep |
| worker_id | Exact pinned local identity |
| build_sha256 | Exact pinned and measured fixture source digest |
| policy_sha256 | Exact pinned policy digest |
| template_id | e2-fixed-sleep-v1 |
| template_sha256 | SHA-256 of the ASCII E2 FIXTURE_CODE constant |
| input_assets | Empty array only |
| parameters | Exactly duration_ms, integer 1–5000 |
| limits | Exactly timeout_ms (integer 1–5000), network (deny), provider_spend (integer 0), retries (integer 0) |
| output_type | fixture_receipt |

The signed job digest binds the empty asset manifest, not actual media.
E4 and later must implement and test the independent asset registry, rights
and immutable asset digest checks before any nonempty manifest is allowed.
No path, URL, command, executable, flags, script, media, output directory
or user-selected adapter is accepted. The network flag describes the only
permitted fixture contract; it is not OS-enforced egress isolation.

## Detached approval

Approval is a separate UTF-8 JSON object of at most 2048 bytes with exactly:
schema_version (integer 1), kind (fixture-approval), issuer (AIphaD0c),
key_id (pinned public-key digest), job_sha256 (digest of the exact job bytes),
issued_at and expires_at (UTC integer Unix seconds). The validity interval is
issued_at <= now < expires_at, at most 1800 seconds, and the complete
requested timeout must fit before expiry at admission. Time comes from the
trusted host clock, not the job. No clock synchronization or anti-rollback
attestation is claimed.

Signature is a separate 64-byte Ed25519 signature over the concatenation of
the ASCII domain string AIphaD0m/E3/fixture-approval/v1, a single zero byte,
and the exact approval document bytes. Do not normalize, reserialize or
strip whitespace after signing. The signed digest binds the exact job bytes,
including whitespace, parameters, identity, template, empty input manifest,
build, policy, output type and limits. Changing any byte invalidates the
binding or signature. Verification uses pyca/cryptography's Ed25519 API,
not an in-house implementation.

## Integration and replay

run_approved_fixture verifies the signature and context, then enters the
shared E2 fixture supervisor. Under its single-worker lock it rejects an
already recorded job ID, revalidates approval, atomically writes a queued
receipt, checks local STOP/RUN, and reverifies immediately before dispatch.
During the child run and before the successful receipt it checks the approval
time window in addition to the monotonic timeout and local stop state.
The receipt records exact job/approval digests, key ID, worker/build/policy,
issuance and expiry. Successful, blocked, failed and cancelled claimed jobs
cannot reuse their IDs, including with another valid signature. Invalid
proposals rejected before a claim do not consume IDs. The replay journal is
local to a private fixture root; deletion, rollback or use of a different
root is not globally protected. The unsigned E2 entry point remains only for
trusted developer regression tests and is NOT a production interface.

There is no remote or public job endpoint, production signing authority,
automatic retry, publishing, runtime permission change or new secret.
A signature alone never overrides the E2 stop latch or D2 deny-by-default.
Hostile same-UID code, mutable trusted context, clock tampering, restored
journals and compromised owner keys are outside the present fixture model.
Key custody, authenticated policy/asset registry, OS isolation, revocation
refresh, durable production replay protection and a separate Carbon-reviewed
capability amendment are prerequisites for actual worker execution.

## Tests

The existing required D1 security workflow and the full site test suite run
tests/test_e3_job_protocol.py. For a trusted local test checkout with
Python 3.10+ and the pinned optional E3 dependency already installed:

```sh
python3 -m unittest discover -s tests -p test_e3_job_protocol.py -v
```

The added direct dependency is cryptography==51.0.1, pinned in CI and in
the optional E3 package extra. This is not a full transitive hash lock or a
reviewed offline production installation. Do not install on the production
Mac until Carbon reviews dependencies and local isolation. CI uses ephemeral
keys, synthetic jobs and the fixed E2 child only.
