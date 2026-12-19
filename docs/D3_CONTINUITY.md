# D3 — Continuity, Recovery & Emergency Stop

Proposed v0.1 for Carbon review. No new authority or credentials are granted.

## Scope and trust boundary

The fail-closed D3 gate applies to six existing privileged operations:
C1 issue synchronization, C3 external observations, C4.2 live inference,
C4.4 review issue writes, preflight staging and branch creation.
The gate is a separate necessary precondition, not an authorization token.
D1/D2, actor checks, approvals, quotas and evidence controls remain mandatory.
The gate checks the exact string RUN; missing, blank, STOP or other values
block the operation. No automatic resume or retries.

Offline checks, read-only diagnostics and C4.5 reports remain available.
C1 public link checks precede its issue-write gate. C4.2 dry-run preparation
does not require RUN. Site builds and publication from reviewed main are
outside this automation gate; disable the site workflow separately if needed.
CodeQL, Dependabot and external schedulers are not controlled by D3.

With K6, D1 checks job permissions, dependencies and the placement of all
six D3 gates offline. Before its gate, the C1 monitor already has a token
with issue write access. C3 can reserve Brave quota and upload the receipt
before its gate. STOP blocks the six protected operations in jobs that
receive it. It cannot revoke issued tokens, release reservations or cancel
steps already running. STOP cannot revoke AIphaC0d's separate GitHub
connection or remove an existing branch. During a suspension, leave
pending branches untouched and suspend draft opening in ChatGPT as well.

## Carbon configuration (required before production activation)

1. As AIphaD0c, open Settings > Environments and create d3-automation.
   Restrict deployments to main (protected branch / selected branch).
   Do not grant additional bypass privileges. Verify environment protection.
2. In that environment only, create the environment secret
   D3_AUTOMATION_ENABLE with value STOP. Use RUN only after Carbon approval.
   This is a control value, not an API credential. Never put the same name in
   repository or organization secrets: GitHub's secret fallback could otherwise
   defeat the absent-environment fail-closed behavior. Keep the environment
   secret explicitly STOP rather than deleting it. Only Carbon should manage
   the environment. The connector cannot configure or verify these settings.
3. Before merging, decide whether to resume with RUN (normal operation) or
   STOP (maintenance). Without the secret the new privileged steps fail closed.
   Ensure no same-name repository/organization secret exists.
4. Verify required independent owner review and main protection in GitHub.
   The stop gate does not defend against actors able to change trusted workflow
   code or its inputs, nor against arbitrary direct API access.

## Emergency stop and incident handling

- Set the environment secret to STOP. This applies to new jobs obtaining
  the environment secret; do not assume already queued/running jobs refresh it.
- Immediately disable C1 link monitor, C3 external signals, C4.2 proposals and
  C4.4 maintenance loop in Actions, and cancel all their queued/running runs.
  If publication is implicated, disable/cancel Site build and deployment too.
  For a full incident, pause other schedulers and Dependabot as appropriate.
- Revoke compromised provider tokens and AIphaC0d access if warranted; use
  provider-side quotas/stops for paid APIs. Do not rely on cancellation to undo
  requests or mutations already made. Preserve logs and run/commit IDs without
  copying credentials into public artifacts.
- Inspect C4.5 and provider usage; reconcile issues, branches, PRs and Pages
  publication with the last independently verified revision.
  STOP may intentionally produce failed privileged steps; classify these as
  planned suspension, not evidence that a write succeeded.

## Recovery and continuity

Baseline at proposal creation: e5f6145ded5e7eb22a2dff91c76df4270aadb958
(PR #23, D2 v1.1). A baseline is not a permanent last-known-good pointer.
Record the exact approved revision and successful build/scan IDs before
each recovery. Do not choose a revision solely because a workflow succeeded.

Carbon maintains an encrypted, access-controlled offline mirror and bundle,
outside the public repository and GitHub Actions artifacts. For example, from
a private local directory on a trusted workstation:

```sh
git clone --mirror https://github.com/AIphaD0c/AIphaD0ctrine.git archive.git
git -C archive.git fsck --full
git -C archive.git bundle create ../aiphad0ctrine-backup.bundle --all
git -C archive.git bundle verify ../aiphad0ctrine-backup.bundle
git clone --mirror aiphad0ctrine-backup.bundle restore-check.git
git -C restore-check.git fsck --full
git -C archive.git rev-parse refs/heads/main
git -C restore-check.git rev-parse refs/heads/main
```

Compare the two main SHAs; also compare required branch/tag refs. Store bundle
and recorded SHA separately, encrypted, with restricted access. Repeat after
approved changes and periodically verify a test restore. A bundle does not
contain server rules, secrets, Actions logs/artifacts, issue/PR metadata,
Pages settings, provider data, LFS objects or local production media.
Back up those separately as appropriate; never export secrets into the
public repo. The example is a manual recovery drill, not an executed backup.

Restore to an isolated local checkout first. Run the existing unit/security
tests and full site build; verify canonical content, links and artifact.
If main needs repair, prefer an ordinary revert/fix PR reviewed by Carbon;
do not force-push, bypass rules or autonomously republish a stale artifact.
If GitHub is unavailable, maintain the last known good site and wait for
Carbon's decision rather than attempting an unapproved migration.

Resume only after root cause, permissions, secrets, provider quotas and
last-known-good evidence are reviewed; re-enable workflows while STOP is
set, verify no privileged work starts, then set RUN explicitly and observe
a single controlled run. Existing C4.4 approval requirements still apply.

## Limits

This proposal adds workflow-side cooperative gates and D1 regression checks.
It is not a global kill switch, not a live revocation of an issued token, and
not a transactional rollback. GitHub environment settings and actual backup,
restore and stop/resume drills require Carbon action. No automated backup,
off-site storage, external worker, or changes to D2 policy are asserted.
