# E2 — Offline Local Worker fixture prototype

E2 v0.1, proposed for Carbon review. This is a developer test harness, not a
production worker. It deliberately has no public CLI, daemon, inbound endpoint,
remote job intake, production assets, renderer, or new D2 capability.
D2 local_worker stays empty. No Mac installation or host isolation is claimed.

## Implemented

- A fixed synthetic operation: start an isolated Python interpreter with a
  constant sleep fixture, one bounded integer argument, no shell and empty
  inherited environment. Duration and timeout are each 1–5000 ms.
- The trusted test caller supplies a disposable private directory (0700).
  State files are 0600, regular and single-linked; directory-relative
  operations pin the opened directory and reject symlink reads. No arbitrary
  path or command is supplied by a fixture. The root and its parent must
  nevertheless be trusted; same-UID attackers are outside this model.
- A nonblocking advisory lock admits one job at a time per private root.
  Exact job IDs are 32 lowercase hex characters; a durable receipt prevents
  duplicate execution, including a previously blocked ID.
- RUN must be exact and refreshed within 30 minutes. STOP persists through
  restart. Missing, invalid, future-dated, stale or unsafe control state blocks
  dispatch. Control is checked before, during and after execution.
- A monotonic watchdog checks every 20 ms (target, not a real-time guarantee).
  STOP or timeout terminates the child process group with bounded TERM/KILL
  escalation. The fixture never spawns descendants. Interrupted/corrupt
  journals latch recovery-required and STOP; no automatic recovery or retry.
- Per-job atomic JSON receipts retain state transitions, timestamps, fixture
  digest, exit code and fixed reasons. No media or external export.
  State sequence is QUEUED -> RUNNING -> FIXTURE_COMPLETE or
  BLOCKED/CANCELLED/FAILED. E3's authenticated approval and E6's media
  verification are deliberately absent.

The fixture controller and worker are the same OS identity in the tests.
This does not prove Carbon-only control, OS network isolation, memory/disk
quotas, safe execution of arbitrary media, or protection against hostile local
code. The child is intentionally incapable of ingesting job-supplied code;
network is not used by the fixture, but OS-enforced egress denial is not
implemented. A crash of the supervisor cannot guarantee immediate termination
of an orphan child; the fixed child self-exits after at most five seconds.
A real renderer needs an external supervisor and verified process cleanup.
The journal is intentionally unpruned for a disposable test root; retention,
storage limits and authenticated state belong in the production protocol.

## Synthetic regression test (not production installation)

From a Carbon-reviewed checkout on a trusted Mac or Linux test host, using
an existing trusted Python 3.10+ interpreter, no package install is required:

```sh
python3 -m unittest discover -s tests -p test_e2_fixture_worker.py -v
```

Tests create and clean temporary directories, start only the fixed synthetic
child and do not read production media. CI uses the same tests on Linux.
Do not clone or run unreviewed code on the Mac; pin the accepted revision.
Do not use the test harness as a background service or point it at private
media directories. A disposable offline test VM is preferred.

## Local activation gate (not yet implemented or executed)

Before any actual worker capability, Carbon must approve a separate D2
extension, establish a dedicated non-admin account or isolated VM,
verify denial of access to the owner home, iCloud, credentials and network,
and review local STOP ownership, signed job approvals, crash supervision and
resource ceilings. A distinct private owner-controlled stop latch is required;
GitHub D3 RUN does not enable the Mac. E3 adds the job/approval protocol
before any renderer; E4 tests the trusted adapter and enforceable host limits.
Complete D3.2 before using irreplaceable production assets.

No local account, credential, service, network permission, host change,
or production task was created by this PR.
