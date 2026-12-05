# E4 — Blender Preview Adapter v0.1

Synthetic, offline development fixture only. D2 local_worker stays empty;
this change grants no production execution capability, creates no real Carbon
key or approval and installs nothing on the Mac. E3's fixture protocol is
unchanged. No real-person likeness, private media or external .blend files
are admitted.

## First visual fixture

A fixed beveled cube rotates above a dark floor, with two area lights and a
fixed camera. The reviewed Blender Python scene constructs all geometry and
materials from scratch, uses Cycles CPU with eight samples, a fixed seed,
two render threads and RGB 8-bit PNG output. No user script, loaded scene,
asset, renderer flag, executable or path can be supplied in the job.
Deterministic scene inputs do not promise bit-identical pixels across Blender
versions, hardware or drivers. GPU/Metal is intentionally not enabled.

## Signed preview job

Uses E3's strict bounded JSON parsing, pinned owner key, detached Ed25519
signature and exact-byte SHA-256 binding. Separate approval kind
preview-approval and signing domain AIphaD0m/E4/preview-approval/v1 followed
by one zero byte prevent reuse of E3 sleep approvals. The E4 build digest
binds the SHA-256 digests of blender_preview.py, preview_scene.py,
job_protocol.py and fixture_worker.py, in that order, with domain prefix
AIphaD0m/E4/source-build/v1 and a zero byte. It is not host attestation.

The closed job uses the E3 fields plus blender_sha256. The only operation is
fixture.render_preview, output_type is png_sequence, and template_id is
e4-synthetic-cube-v1. The template hash binds exact preview_scene.py bytes.
The empty input_assets list remains mandatory. Job ID, worker, policy,
source-build and Blender executable digest must match trusted local context.
A job cannot supply the public key or local executable path.

| Parameter / limit | Allowed |
|---|---|
| width, height | 320×180, 640×360 or 1280×720 |
| frames | integer 1–120 |
| fps | integer 24 |
| device | CPU only |
| timeout_ms | integer 1–600000 |
| scratch_bytes | integer 1–5 GiB (including output) |
| output_bytes | integer 1–1 GiB, no larger than scratch |
| network | deny |
| provider_spend, retries | integer zero |
| approval window | at most 1800 seconds, full timeout must fit |

The resolution presets and eight CPU samples/two threads are conservative
engineering choices for the first fixture, not measured M5 Pro performance.

## Execution and result

The local test harness supplies a trusted, absolute Blender executable path
and independently pinned binary digest, source build, policy digest, worker
identity and owner public key. The adapter verifies approval and revocation
snapshot, takes the existing E2 private-root lock and claims the job in the
same durable journal as E2/E3. Any already claimed ID is denied. STOP,
missing/stale control, low disk space or changed binary prevent launch.
Approval is rechecked under lock and before launch. The fixed scene bytes
are copied into a fresh private staging directory and compared to their
signed hash. The immutable trusted executable path and reviewed source
checkout remain prerequisites. Hashing one executable does not authenticate
the Blender app bundle, its dynamic libraries or the operating system.

The fixed argument vector uses background/factory-startup, disabled autoexec,
offline mode, two threads, nonzero Python error exit and one reviewed script.
Only three bounded integers follow the separator. There is no shell and the
child receives a small environment with private HOME/temp/cache paths, not
inherited secrets. The Blender 5.0 manual documents these options:
https://docs.blender.org/manual/en/5.0/advanced/command_line/arguments.html

The supervisor checks local RUN, expiry, monotonic timeout and stage budget
at approximately 100 ms intervals. It uses the existing E2 process-group
termination routine on cancellation, timeout or error. Stage checks reject
symbolic links, special files, excessive entries/depth, individual frames
above 16 MiB, scratch/output budget excess and free space below 50 GiB.
A successful child exit is insufficient: require exactly the expected
numbered PNGs, RGB mode, requested dimensions and successful verification and
decoding using Pillow. The receipt includes input/approval/build/policy/
binary/template hashes, frame count, dimensions, fps, bytes, aggregate
manifest digest and elapsed time. Output always stays in the private
render-JOB_ID directory. Successful fixtures are labelled FIXTURE_COMPLETE
for E2 recovery compatibility, not published or owner-exported. Incomplete
or invalid output stays quarantined, claimed IDs cannot be reused, and
unexpected supervisor errors latch manual recovery.

## Limits and host prerequisites

Checks are cooperative, not hard quotas. A fast-writing child could exceed
a budget between checks; cancellation and validation are not hard real-time.
Blender's offline flag is not an OS network sandbox. No memory or unified
GPU-memory cap is implemented. No claim is made about cleanup of escaped
descendants after a supervisor crash, executable-bundle integrity, protection
from same-UID attackers, clock rollback, or journal rollback/deletion.
The root and parent and executable/checkout are trusted; this is not a
general-purpose adversarial filesystem sandbox. The existing E2 recovery
latch and replay protections are test-only, per private root. No export or
autonomous restart exists.

Actual production requires the separate D2 capability amendment, verified
local non-admin isolation and network denial, hard resource limits and
external crash supervision, key custody, and D3.2 before valuable assets.
Do not connect a public repo to a local command executor. E5 may consume a
validated private PNG sequence; neither E4 nor E5 may publish automatically.
Metal support, device choice, measured rendering times, memory behavior and
thermal/disk envelope must be tested separately on the actual M5 Pro.

## Verification

The required D1 job and full site unit suite run
tests/test_e4_blender_preview.py. Default tests use ephemeral signing keys
and synthetic PNGs from a renderer test double; the STOP/timeout test uses
a real bounded Python subprocess, not Blender. Scene syntax is parsed, not
executed in CI. The optional real Blender test is deliberately skipped unless
explicitly enabled by a trusted local operator. No Blender install/download
was added to GitHub workflows. E4 uses cryptography and Pillow already pinned
in CI, with an optional E4 package extra; no new CI package.

For a reviewed checkout in a disposable, offline test VM with trusted Python
and dependencies installed:

```sh
python3 -m unittest discover -s tests -p test_e4_blender_preview.py -v
```

Optional real smoke: after independently verifying the installed Blender
bundle/executable and setting a safe isolated environment with >=50 GiB
free disk, Carbon may explicitly set AIPHAD0M_E4_MANUAL_SMOKE=1,
AIPHAD0M_E4_BLENDER_PATH (absolute executable, not .app directory), and
AIPHAD0M_E4_BLENDER_SHA256 (independently reviewed expected digest) for the
same test command. On macOS a typical executable location is
/Applications/Blender.app/Contents/MacOS/Blender; verify the real path and
installed version rather than assuming it. The test renders one 320×180
frame in a disposable temporary directory and cleans it up. It is not a
production activation, and its temporary signing key is not Carbon's real
key. Do not populate those variables in CI or on a non-isolated production
host. Actual Blender/API compatibility and pixel output remain unverified
until this test has passed on a trusted host.
