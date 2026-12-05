# F6 — Proposal for bounded local production authority

Discussion draft for Carbon. This document proposes the limits of a
future D2 capability and grants no authority. The current E7 operation
remains fixture-only. A follow-up implementation and D2 amendment
require separate review after prerequisite evidence is complete.

## Proposed first authorization

Authorize at most one manually initiated local cycle per explicit Carbon
approval. Fix an owner-selected asset list, recorded rights and checksums,
plan and job IDs, enrolled worker, approved build and tools, trust state,
and output location before dispatch. Permit only the reviewed E4 render,
E5 assembly and E6 verification stages, in order. Require a separate,
exact-byte Carbon signature for each stage once predecessor evidence exists.

Use one cycle, 30 minutes total including approval waits, at most
10 minutes per stage, at most 5 GiB aggregate scratch, up to 1280 × 720
and 120 frames, no network, zero external spend and no automatic retries.
Apply configured host and guest resource limits independently of the
application checks. State per-stage output limits in the signed plan.
Keep custody of all outputs local. Carbon performs the separate artistic
review, publication decision and any export.

## Before implementing or admitting a real cycle

- Confirm F2 isolation against the selected production media toolchain,
  externally controlled STOP, crash cleanup, resource ceilings and
  independent local enrollment.
- Complete F3 owner custody and live fingerprint enrollment. Verify that
  missing, stale or mismatched trust blocks admission.
- Obtain Carbon's F4 sign-off on a repository restore and custody of an
  encrypted offline copy. Cover any project-specific assets separately.
- Complete F5's real media and Final Cut Pro import checks on the target
  deployment path. Record pinned tool identities and measured results.
- Review a separate implementation and policy diff. It must bind the
  resource envelope and approved asset rights, enforce local STOP and
  reject stale approval or unsupported operations. Test failure and
  forbidden-operation cases before changing the canonical capability
  manifest.
- Carbon must explicitly approve the policy amendment and the specific
  F7 production plan. A merged discussion draft, a CI result, and a
  GitHub RUN value carry no local production authority.

On interruption, revoke the local lease and quarantine partial output.
A resumed or replacement cycle requires new IDs and fresh approvals.
Keep worker admission in STOP until all applicable gates pass.
