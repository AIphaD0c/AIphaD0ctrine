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
- CODEOWNERS designates the owner for the whole archive. Review enforcement
  requires server configuration.
- Local reports and credentials are excluded from Git and report directories
  from Jekyll. A limited tracked-text scan detects common credential formats
  and private filenames without printing matched values.
- Dependabot includes the AIphaD0m Python project.
- C4.4 cannot stage or publish an approved draft PR unless main is reported
  protected and the active branch rules include deletion protection, force
  push protection, required pull requests with at least one approval and
  stale-approval dismissal, and strict required checks for D1 policy, build
  and the three CodeQL jobs. A missing/invalid rules response blocks writes.
  Read-only monitoring, proposals and review issue triage remain available.

## Repository owner: activate server protection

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

Require resolved review conversations. Where supported, require code owner
review and approval of the most recent reviewable push. A PR author cannot
approve their own PR: if the owner authors a PR (including an integration
attributed to the owner), a separate trusted human reviewer with write
access is needed for a one-review rule. Do not silently relax the rule or
give the agent bypass privileges. Verify reviewer availability before
activation. CODEOWNERS review can also block owner-authored PRs if the only
code owner is the author; add a trusted independent code owner if needed.
A GitHub Actions bot-authored maintenance PR can be reviewed by the owner.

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
  Leave automatic approval disabled. GitHub combines the ability for
  Actions to create and approve PRs into one setting; C4.4 needs PR creation
  but never calls approval. Enable that setting only after server-side
  protections are active, if draft PR creation is desired. Otherwise
  leave it off and use manual PR creation.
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

For generated C4.4 PRs, if the GITHUB_TOKEN event does not trigger checks,
run the site, CodeQL and D1 workflows manually on the candidate branch.
Never merge without the required checks. Main still requires human review.
