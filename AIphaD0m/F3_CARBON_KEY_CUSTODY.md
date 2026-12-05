# F3 — Carbon signing identity and key custody

Status: proposed for Carbon review. This procedure covers the local approval
signing identity. Its acceptance requires Carbon to approve the custody
arrangement and complete the witnessed enrollment and recovery checks.

## Signing and verification boundary

Carbon controls a dedicated, local, offline signing environment and reviews
each exact approval payload before signing it. Keep the signer separate from
the worker VM, the development checkout, automation and GitHub Actions.
Provision the worker with only the trusted public key, policy and current
revocation state. Confirm the full key ID with Carbon over an independent
channel before pinning it.

The E3–E7 approval protocols use Ed25519 and a detached signature over each
protocol's domain prefix (including its NUL separator) followed by the exact
approval bytes. The key ID is lowercase SHA-256 of the raw 32-byte public key.
The approval must bind the exact job or plan digest and the relevant pinned
context. E7 signs a cycle plan and retains separate approvals for E4, E5 and
E6 after the predecessor evidence exists. Use the existing issuer, lease and
context checks. Carbon opens, reviews and confirms each signature manually.

## Proposed custody and enrollment

1. Carbon approves a separate signing environment, the primary offline
   storage, the physically separate recovery copy, the unlock-secret
   custody and a trusted implementation before creating the real key.
2. Generate one Ed25519 key in the signing environment. Store it as an
   encrypted PKCS #8 container on the approved primary offline storage.
   Record the encryption recipe and tested recovery-tool version privately.
   Use a high-entropy unlock secret kept separately from both containers.
   Keep the private key and unlock secret out of the worker, synced folders,
   logs, source control, chat and shell arguments.
3. Create and verify a separately stored encrypted backup. Keep the primary
   offline except during an approval or a planned recovery exercise. Limit
   any unlocked session to the approval task. Carbon retains sole custody of
   the unlock mechanism.
4. Derive and independently compare the public key fingerprint. Record
   the public key, fingerprint, purpose, validity decision and custody
   completion privately. Provision the verifier from that trusted record
   with the worker stopped. Keep test and production trust stores separate.
   Capability admission remains subject to F6.

The encrypted PKCS #8 format is supported by the cryptography serialization
API. Select and pin the encryption recipe and runtime at enrollment.
[Serialization reference](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/serialization/)

## Restore, rotate or revoke

Restore the backup in a clean offline signing environment. Compare the
derived public key fingerprint with Carbon's independent record before using
it. Verify a non-production challenge under a dedicated test domain before
closing the recovery session. Never import or re-enroll a revoked key.

For planned rotation, Carbon sets STOP, generates a successor under the
approved custody procedure, verifies its fingerprint independently, and
replaces pinned trust in all active verifier contexts together. Retire the
old key ID, invalidate active leases and verify old approvals are rejected
before considering further dispatch.

For suspected exposure or loss, set STOP immediately and quarantine affected
cycles. Retire the old key ID in a Carbon-controlled revocation record.
Refresh every verifier and confirm that stale trust snapshots cannot re-enable
the worker before dispatch is considered. Confirm the denial on the actual
target with test material. Keep STOP set if verifier state cannot be
confirmed. Carbon alone approves the new trust state and any later dispatch.

## Acceptance evidence

Record evidence privately and omit key material and storage locations from
GitHub.

| Check | Evidence required |
| --- | --- |
| Separation | Carbon controls the signer and unlock mechanism. The worker has public trust material only. |
| Backup | Restore from the separately stored encrypted copy offline, derive the expected public fingerprint and verify an independent challenge. |
| Approval | Exact-byte signatures from disposable keys pass E3/E7 and the required E4–E6 stage domains. Changed bytes and the wrong domain fail. |
| Rotation and revocation | Old or revoked approvals fail. The successor succeeds under updated trust. STOP survives stale or missing trust state. |
| Authorization | Carbon records the custody and recovery decision. The F4 recovery exercise and later activation gates remain separate. |

The initial local development rehearsal used in-memory disposable keys.
It confirmed encrypted PKCS #8 round-trip recovery, rejection of missing or
incorrect passwords, E3/E7 verification after recovery, revocation rejection,
and successful successor verification. Physical backup custody and the
owner-operated ceremony require separate evidence.
