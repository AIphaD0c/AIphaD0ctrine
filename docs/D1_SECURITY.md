# D1 — Repository security and owner activation

## What the repository now enforces

- The D1 policy job runs on every pull request and main push; site builds
  also run it before generation. It checks explicit least-privilege
  permissions, allowed write jobs and secret scopes, immutable action
  references, bounded timeouts, hosted runners, checkout credentials and
  event guards. Workflow-run chains require the same repository and main
  branch; PR and external branch code receive no live provider secrets.
- CodeQL scans Python, JavaScript/TypeScript and Actions workflows on all
  pull requests, main pushes and a weekly schedule.
- D1 checks that `.github/CODEOWNERS` has the single rule `* @AIphaD0c`.
  GitHub enforces owner review only when the server rule is active.
- Local reports and credentials are excluded from Git and report directories
  from Jekyll. A limited tracked-text scan detects common credential formats
  and private filenames without printing matched values.
- Dependabot includes the AIphaD0m Python project.
- C4.4 cannot stage an Apple link or create its branch unless main is reported
  protected and the active branch rules include deletion protection, force
  push protection, required pull requests with at least one approval,
  mandatory code owner review, stale-approval dismissal and strict checks for D1 policy, build
  and the three CodeQL jobs. A missing/invalid rules response blocks writes.
  Read-only monitoring, proposals and review issue triage remain available.

## CodeQL comparison on pull requests

D1 checks that `.github/workflows/codeql.yml` runs the same three scans on
main pushes and pull requests. The `codeql` job uses `matrix.language` for
the required check name, language and [analysis category](https://docs.github.com/en/code-security/reference/code-scanning/workflow-configuration-options#analysis-category).
Changing a category can leave an older configuration on GitHub even after
all three scan jobs succeed. D1 cannot inspect or retire that server state.

The [switch to three languages](https://github.com/AIphaD0c/AIphaD0ctrine/commit/486374c2615591b0f21e2c33b719015f2c978307)
replaced the implicit Python category `.github/workflows/codeql.yml:codeql`.
If [the comparison warning](https://github.com/AIphaD0c/AIphaD0ctrine/runs/164490184819)
names that exact configuration, perform this one-time check on `main`:

1. In **Security and quality → Code scanning → Tool status → CodeQL**,
   verify current results for `/language:python`, `/language:javascript-typescript`
   and `/language:actions`. Keep all three. Check the last run, file and rule
   coverage and alerts of the old Python configuration against its replacement.
2. Stop if the old entry is absent, ambiguous, still active or has unexplained
   findings or coverage gaps. Otherwise [delete only the obsolete configuration](https://docs.github.com/en/code-security/how-tos/find-and-fix-code-vulnerabilities/manage-your-configuration/use-the-tools-status-page-for-code-scanning#removing-configurations)
   without a language suffix. Review the alert impact before confirming.
   This can change alert states. Re-running the affected analysis
   [restores its configuration](https://github.blog/changelog/2023-03-10-delete-stale-code-scanning-configurations-to-close-outdated-alerts/).
3. Check a fresh pull request analysis against main. Verify all three jobs
   and the separate **CodeQL** comparison. Require a completed comparison
   without a missing configuration and review any reported alerts.

## K1 and K2 — Owner review and delegated access

Edit the existing active `D1-main-governance` ruleset on the default branch.
Under **Require a pull request before merging**, select **Require review from
Code Owners**. Keep the existing single approval, stale-review dismissal, five
required checks and empty bypass list. Verify the saved rule reports
`require_code_owner_review: true`. A pull request cannot enable the server rule.
Until it is enabled, C4.4 blocks staging and creating Apple link branches.
Monitoring and routine review issues continue.

AIphaC0d prepares changes. AIphaD0c reviews and merges through the owner's
GitHub session. Keep automated GitHub access for this project on AIphaC0d
without fallback to the owner account. A write collaborator can still merge
an already approved change under a review-only ruleset. The account used
for an approval does not prove which person or application operated it.

The manual C3 release reservation, C4.2 live request and C4.4 branch request
require the original Carbon account ID and login, matching triggering login,
the original repository and owner IDs, main, and a first attempt. Scheduled
C4.2 runs keep their existing daily limit. The Actions environment is trusted
only in reviewed workflows. Local environment variables cannot establish
identity. These checks do not change app permissions or GitHub user roles.

## K7.2 — Carbon review of sensitive changes

For changes in `.github/`, `scripts/`, `docs/D*`, the artist registry,
Brave budget or dependencies, use the PR template to explain permissions
and secrets, costs and API calls, and external effects. Include the same
fields when creating a PR through an API. State which items are unchanged.

Open the D1 run summary and compare the description with **Files changed**
at the latest revision. D1 compares the PR merge with its base locally.
It counts job-level token grant changes and jobs gaining or losing secret
references. Cost and external-effect hints use paths only. Inspect actual
providers, triggers, job conditions, secret scopes and writes in the diff.
If the comparison is unavailable, inspect all three areas directly.
The PR can change the reporting code itself. The summary is advisory
and adds no new approval, timer, token scope or PR comment.

## Repository owner: initial server setup if no ruleset exists

After this PR has been merged and the new check names have appeared, open
Settings > Rulesets > New ruleset > New branch ruleset.

Name: D1-main-governance. Enforcement: Active. Target: main. Bypass list:
empty. Never grant GitHub Actions, ChatGPT/GitHub integrations or other
automation bypass privileges.

Enable Restrict deletions, Block force pushes, Require a pull request before
merging, and Require status checks to pass. Required approvals: 1.
Dismiss stale approvals when new commits are pushed. Require branches to be
up to date. Require these checks from GitHub Actions (select the actual
reported checks, not a similarly named external status):

- D1 policy
- build (Site build and deployment)
- CodeQL (python)
- CodeQL (javascript-typescript)
- CodeQL (actions)

Require code owner review. Consider resolved review conversations and
approval of the most recent reviewable push. A PR author cannot
approve their own PR: if the owner authors a PR (including an integration
attributed to the owner), a separate trusted human reviewer with write
access is needed for a one-review rule. Do not silently relax the rule or
give the agent bypass privileges. Keep the sole owner as reviewer by
having AIphaC0d author the PR. Owner-authored PRs can be blocked.
For K7.4, GitHub Actions prepares the commit. AIphaC0d opens the draft.

A scan job completing successfully means analysis completed, not that
there are no findings. In the ruleset, if available, enable Require code
scanning results with CodeQL and block high/critical security alerts.
Review existing alerts before activation. Do not enable merge queue or
linear history as part of this baseline.

## Repository owner: verify settings

- Settings > Advanced Security (or Security and quality): enable secret
  scanning alerts, push protection, Dependabot alerts and security updates.
  Resolve or revoke real leaked keys, never bypass a real detection.
- Settings > Actions > General: default token permissions read-only;
  require approval for all outside collaborators' fork workflow runs.
  Allow only trusted actions; require full SHA pins where available.
  Leave **Allow GitHub Actions to create and approve pull requests** off.
  The C4.4 `prepare-branch` job needs only `contents: write` and `actions: read`.
  AIphaC0d uses its own GitHub connection outside Actions to open the draft.
- Settings > Environments > github-pages: restrict deployment to main.
  Consider an owner-reviewed environment for the C4.4 writer in a later
  change. Do not add a nominal unprotected environment as a safety claim.
- Use phishing-resistant 2FA/passkeys for owner access and review installed
  GitHub apps, PATs and API scopes. Never put personal tokens on the Mac
  or in a public repo. Verify that previously exposed keys are revoked.
- Enable private vulnerability reporting.

A required-check ruleset must be verified in the GitHub UI, including
source app and bypass list. The runtime rule endpoint reports effective
rules, not all bypass identities. The repository code cannot administer
these settings or attest that they are configured correctly. No server
settings have been changed by D1.

## Boundaries

The policy is a deliberately bounded static check, not a general shell
analyzer, history scanner, binary archive scanner or proof of absence of
vulnerabilities. It does not prevent a privileged actor from modifying
the policy itself: protected review and server-side enforcement are
essential. Full backup/recovery, dependency hash locking, local Mac
agent isolation and budget/credential governance are separate work.
Public archive AIphaD0m/AIphaD0m_v0.1.zip should be reviewed separately
before it is replaced or distributed further.

Check all five required results on the draft's current head commit.
The branch preflight alone does not satisfy those checks or Carbon review.
See [K7.4 draft opening](MAINTENANCE.md#k74-draft-opening).
