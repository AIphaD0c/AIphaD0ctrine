# E1 — AIphaD0m Production Architecture

Version 0.1 — proposed for Carbon review

**LLM proposes. Deterministic code disposes. Carbon governs.**

## 1. Scope and authority

E1 specifies the production plane of AIphaD0m, complementing rather than
replacing the experiential architecture in [ARCHITECTURE.md](ARCHITECTURE.md).
The first deliverable is a reproducible offline flat-screen audiovisual
prototype; real-time embodiment, stadium interaction and immersive delivery
remain the longer-term domain roadmap. Blender is a proposed first rendering
adapter, not a decision to bind the core to one engine. Final Cut Pro is an
optional downstream editorial endpoint, not the execution authority.

This is a design document only. D2 Constitution v1.1 and the reviewed
machine-readable v1.0 policy remain authoritative. The current local_worker
capability list is empty; E1 does not authorize or install any worker, launch
a renderer, create credentials, extend budgets, change canon or publish media.
Any new execution capability requires a separate Carbon-reviewed D2 amendment
and implementation review. D3.1 RUN/STOP/RUN has verified the existing GitHub
C4.4 gate, not a Mac stop mechanism. Complete the D3.2 backup/restore drill
before admitting irreplaceable production assets or unattended production.

Baseline: D3 merge b5979e9ec4502549f252594b022775e3ef74a4d4 (PR #24).
Relevant constraints: [D2](../docs/D2_CONSTITUTION.md),
[D3](../docs/D3_CONTINUITY.md), [ETHICS](ETHICS.md),
[DATASETS](DATASETS.md), [ROADMAP](ROADMAP.md).

## 2. Existing implementation and gap

The current Python package is an engine-neutral orchestration skeleton.
Orchestrator.build reads a configuration and combines dramaturgy, identity
and safety events into SessionPlan. The CLI accepts a configuration file and
writes JSON to a configurable output directory. Neither the YAML input nor
the SessionPlan is a privileged job or authorization token. The current CLI
is not a security boundary and must not be remotely exposed.

Retain TimelineEvent and SessionPlan as semantic inputs. Add a separate
production contract, deterministic validator and local runner in later PRs.
Do not pass arbitrary configuration, event metadata or model text into an
interpreter, renderer script, shell or file-system path.

## 3. Planes, identities and trust boundaries

```text
PUBLIC / CONTROL PLANE (GitHub)
 AIphaC0d -> declarative proposal -> reviewed code / schemas
                                    |
                           untrusted proposal bytes
================== no remote execution authority ==================
PRIVATE / OWNER PLANE (Mac, separate Carbon identity)
 Carbon -> trusted local approval UI -> exact job digest + local policy
                |                            |
        trusted asset registry        local stop latch
                |                            |
=================== authenticated local boundary ==================
PRIVATE / EXECUTION PLANE (restricted local worker)
 validated job -> bounded adapter -> staging -> validation -> quarantine
                    |                            |
             private source media        receipt + output hashes
======================= release boundary ==========================
 Carbon reviews -> explicit export -> optional FCP edit -> release decision
```

- GitHub and all external media, model outputs and repository content are
  untrusted job inputs, not authority. No public workflow may run commands
  on the Mac; no self-hosted GitHub Actions runner, inbound SSH, exposed
  execution endpoint, remote shell, unattended desktop control or public
  repository write token on the worker.
- A separately controlled, read-only proposal intake may later pull data
  from an explicitly approved source. E2/E3 start with manual offline import
  and synthetic fixtures, no network retrieval or model/provider calls.
  Never auto-update executable code from a job or a public branch.
- Carbon installs and pins a reviewed worker build and owns local policy,
  approval credentials, asset registry and stop control. A delegated GitHub
  identity cannot mint a local approval. Worker accounts must not have admin
  rights or access to Carbon's home, iCloud, Keychain, mail, private source
  libraries or signing material beyond explicitly staged assets. Validate
  separation with negative tests; macOS file permissions alone do not prove
  full isolation. Use OS-enforced sandbox/network restrictions or an isolated
  VM when needed; no production execution if isolation cannot be verified.
- Worker execution uses only fixed, reviewed adapters and immutable
  job inputs. No plug-ins, shell, arbitrary scripts, command flags, remote
  URLs, package installation or evaluation of code supplied by the job.
  Untrusted .blend files, Python auto-run, drivers and embedded executable
  content are not admitted. Start from trusted, hash-pinned templates.
- Raw media, personal data, assets, local paths and output stay private.
  Optional external status reporting is later work: allowlisted summaries,
  no paths, secrets, media or free-form tool output; Carbon decides what leaves.

## 4. E3 job protocol design (not an implemented schema)

Proposals are closed, versioned JSON documents with a small maximum byte
size, duplicate-key rejection and unknown-field rejection. Each job has:
job_id, schema_version, operation, worker_id, template_id and template digest,
input asset IDs and digests, bounded typed parameters, resource ceilings,
approval expiry and expected output type. Asset IDs resolve through a trusted
local registry, never through paths or URLs supplied by a job. SessionPlan is
a validated data input, not a list of executable instructions.

For E2/E3 use synthetic data only. Candidate initial operations are a local
diagnostic fixture and deterministic session-plan validation; E4 may propose
a bounded render-preview operation after separate review. No actual
operations are permitted by E1.

Approval must bind the exact bytes (SHA-256 digest), worker identity, approved
adapter/build digest, input digests, policy revision, execution ceilings and
expiry. Use a canonical representation specified in E3 or sign the exact
immutable bytes; never reserialize after approval and assume equivalence.
Carbon's approval originates in a trusted local interface or a separately
reviewed signature mechanism, not a proposal field claiming owner approval.
Private approval keys are inaccessible to Silicon and the worker.
Validate signature/approval, expiry, revocation and unique job ID before
starting; atomically claim the job to prevent replay and concurrent duplicate
execution. Revalidate at irreversible boundaries. Reject changed inputs,
unknown operations, stale approvals and missing stop state.

Renderer invocation maps typed parameters to a fixed argument vector, never a
shell. Use absolute trusted executable paths and an allowlisted environment;
no user-derived executable, switches or working-directory escape. Open only
staged regular files, reject symlinks and path traversal, prevent check/use
races by working on private immutable copies. Never load a model-generated
Python script into Blender. No automatic retries after crash, partial output
or resource exhaustion.

## 5. Worker and resource envelope

Target host: Mac mini M5 Pro, 64 GB unified memory, 1 TB storage (planning
assumption, not remotely measured). No performance or installation claim.
Use a dedicated non-admin worker identity, local Python environment with
reviewed locked dependencies, separate scratch/output volume or quota and
a supervisor that can terminate the entire child process group. Prefer
CPU-only synthetic tests initially; E4 benchmarks native CPU/GPU rendering
locally and evaluates Metal support and reproducibility on the actual host.

Proposed initial conservative limits for the first reviewed render-preview
capability (not active configuration):

| Limit | Initial ceiling |
|---|---|
| Concurrent jobs | 1 |
| Job wall time | 10 minutes |
| Preview | 1280 x 720, at most 5 seconds at 24 fps (120 frames) |
| Scratch per job | 5 GiB |
| Output per job | 1 GiB |
| Minimum free disk before starting | 50 GiB |
| Memory target | 16 GiB combined worker/children, measured and enforced as feasible |
| Provider spending / outbound network | zero / denied |
| Retries | zero |
| Approval validity | at most 30 minutes from issuance |

The memory target is not a guaranteed macOS GPU/unified-memory cap.
E2/E4 must establish enforceable host protections, watchdog behavior and
disk limits before enabling render work; if a required limit is unsupported,
deny the job or revise policy with Carbon. Maintain a reserve for Carbon's
interactive work; no unattended full-length rendering until measured and
approved. Any production volume, compute limit or spending expansion
requires separate owner review.

## 6. State machine and local stop

```text
PROPOSED -> VALIDATED -> APPROVED -> QUEUED -> RUNNING -> STAGED
       -> VERIFIED -> REVIEW_READY -> OWNER_EXPORT
Any pre-export state -> REJECTED / BLOCKED / FAILED / CANCELLED
```

Every transition has an explicit actor, timestamp, job and input digest,
policy/build revision and result. APPROVED is not RUNNING; VERIFIED does not
mean published. Terminal states are not automatically restarted. Use atomic
state persistence and a durable replay journal. On restart, mark interrupted
RUNNING jobs failed/cancelled, quarantine partial outputs and require fresh
approval rather than resume silently.

A local Carbon-controlled stop latch is necessary in addition to the existing
GitHub D3 environment secret. Missing, invalid, unreadable or stale control
state denies new jobs. STOP is latched across restarts. Supervisor checks
before dispatch and repeatedly during execution; a stop terminates the child
process group, prevents promotion/export and quarantines incomplete output.
Test actual cancellation latency, subprocess cleanup and persistent latch.
If cancellation is uncertain, block future work and alert Carbon.
Resume requires a separate local owner action, reconciliation of the journal,
and fresh approval for new jobs. No automatic restart from a GitHub RUN value.
No remote STOP integration is claimed: a future authenticated bridge must be
reviewed separately, must fail closed on stale state and must never carry
GitHub environment secrets to the Mac. Until then STOP on GitHub and STOP on
Mac are separate owner actions.

Participant pause/exit and the Safety Agent are separate experience-level
controls; a production kill switch does not substitute for participant safety.

## 7. Data, quality and media interchange

Use a private asset registry of immutable input copies with digest, owner,
rights, consent, approved uses, expiry/revocation and release restrictions.
Check rights for the intended operation and output; public availability does
not establish permission. No real-person likeness, voice, biometric material
or third-party dataset without documented rights. No participant ingestion in
the first prototype. Follow ETHICS and DATASETS; do not claim a synthetic
event actually occurred. Preserve attribution and original inputs.

Deterministic production receipt includes input/output hashes, template and
adapter versions, parameters, timestamps, state transitions, exit code,
resource observations and validation findings. Keep a private local audit
trail with bounded retention, atomic writes and no credentials. Distinguish
reproducible inputs from bit-identical outputs: GPU/rendering may differ by
device or version. Do not equate render completion with semantic or artistic
quality. Verify file type, decodability, frame count, duration, dimensions,
audio sync if relevant, hash and no unexpected files; retain failed output
in quarantine. Artistic, rights and release decisions remain Carbon's.

Blender first delivers a frame sequence or preview video. E5 may assemble
approved audio and frames into editorial interchange, with explicit frame
rate, timebase, resolution and color-space metadata; test ProRes/PCM and
FCPXML compatibility with the actual installed versions before committing
to a format. Final Cut Pro remains Carbon-controlled; no automatic editing,
publishing, uploads or library access by a worker in this phase.

## 8. Delivery sequence and exit tests

| Phase | Deliverable | Gate |
|---|---|---|
| E1 | This architecture | Carbon review; no runtime permission |
| E2 | Offline isolated worker prototype | Local account, deny network/paths, stop/cancel fixtures; no renderer |
| E3 | Strict job and approval protocol | Reject malformed, tampered, expired, replayed and over-limit jobs |
| E4 | Trusted Blender adapter | Synthetic bounded render; watchdog and quota enforcement |
| E5 | Local media interchange | Verify sync, format and rights; manual FCP import |
| E6 | Quality gate and receipts | Corrupt/partial outputs cannot be promoted |
| E7 | Bounded production loop | Explicit capability amendment, D3.2 drill, owner-approved limits and local STOP/RUN exercise |

Phases are engineering milestones, not a grant of rights. E2 design and
offline tests can be prepared under existing development-PR authority; actual
worker operation requires explicit approval of the applicable capability
and local setup. Before unattended operation verify denial of arbitrary
commands, network and private paths; symlink and race resistance; invalid
approval, restart/replay, resource exhaustion, stop while running, and
recovery without stale authorization. Use synthetic fixtures first.

Acceptance of E1 requires Carbon agreement on the architecture, not proof
of implementation. No production service, new dependency, secret,
automation workflow or policy amendment is introduced by this PR.
