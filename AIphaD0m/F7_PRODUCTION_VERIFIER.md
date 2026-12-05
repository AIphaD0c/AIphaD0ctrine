# F7 — Local production approval verification

The F7 verifier validates production plan and stage approvals independently of
the E7 fixture protocol. It runs on Carbon's trusted host. The owner pins the
registered Ed25519 public key fingerprint in a separate configuration record
and calls the verifier with the reviewed D2 envelope and independently
established worker, policy, build and toolchain digests. Incoming requests
cannot set those pins.

## Exact approval bytes and scope

The plan uses the D2 operation run_bounded_local_production_cycle. It binds the
cycle ID, ordered E4–E6 job IDs, asset IDs and content/rights digests, private
output ID, approved context and resource limits. Stage approval binds the
exact plan digest and the predecessor receipt digest supplied by the trusted
host journal. E4 uses a null predecessor.

Sign the NUL-terminated domain followed by the exact detached approval bytes.
Use AIphaD0m/F7/production-plan-approval/v1 for production-plan-approval and
AIphaD0m/F7/production-stage-approval/v1 for production-stage-approval.
The approval fields match the existing E3 field shape. The job_sha256 field
commits to the exact production plan or stage bytes. Read the authority
snapshot once on each verification call. Verify both plan and stage against
that snapshot on every stage call.

## Owner-controlled local trust

The offline trust directory holds the read-only public registry
carbon-ed25519.json and an independently owner-maintained
production-revocation.json. The latter is a closed object with schema_version
(1), issuer (AIphaD0c), key_id, state, checked_at, expires_at, revoked_key_ids,
revoked_payload_sha256 and revoked_approval_sha256. Digests are lowercase
SHA-256. Times are integer UTC epoch seconds. A confirmed snapshot expires
within one hour. Unknown, unconfirmed, stale or unsafe records deny
verification. Carbon updates this file atomically and carries forward prior
revocations. Same-owner host compromise and rollback of owner-controlled
files are outside this verifier's boundary.

Run scripts/check_production_verifier.py with --config-dir pointing to an
owner-only directory containing verifier.json with schema_version (1),
key_id_sha256 and stop_directory. The adjacent Trust directory is the
Carbon public trust directory. Status is diagnostic and always reports
execution_authorized as false.

The verifier starts no work. D2 dispatch remains disabled. The future host
runtime must independently enforce STOP, lease and replay state, journal
ordering, asset and tool digests, OS isolation and resource ceilings.
A verified signature establishes approval of exact bytes. Carbon must
still review and explicitly activate production dispatch separately.
