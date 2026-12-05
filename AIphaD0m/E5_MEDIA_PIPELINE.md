# E5 — Media Pipeline & Editorial Interchange v0.1

Synthetic, offline development fixture only. D2 local_worker stays empty.
This PR does not grant production execution, private-media ingestion,
publishing, export or Final Cut Pro library access. No real Carbon signing
key or Mac configuration is created.

## Scope

E5 assembles the private numbered PNG output of a completed E4 synthetic
preview into a short ProRes 422 MOV with original deterministic stereo PCM
audio, and creates a single-clip Final Cut Pro XML interchange document.
It does not accept arbitrary WAVs or original music yet. The initial audio
is a quiet 10 ms synthetic square pulse at the start of each video frame,
followed by silence. It contains no third-party music.

E4's local receipt and exact numbered PNG manifest are bound to a separate
signed E5 job. The runner compares the source receipt bytes, eligible
terminal state, geometry, frame count, frame hashes and byte count before
launch. It decodes and copies each frame into a fresh private staging
directory. The source files are not changed. The E4 journal is trusted local
state, not an independently signed renderer attestation; the E5 signature
binds its exact bytes and the checked frame manifest.

## Signed contract

E5 reuses E3's bounded strict JSON parser and pinned Ed25519 verification
but uses a separate domain: AIphaD0m/E5/media-approval/v1 followed by one
zero byte. The approval kind is media-approval. A fixture or preview
approval from E3/E4 is not an E5 approval.

The job has the E3 fields plus ffmpeg_sha256 and ffprobe_sha256. The only
operation is fixture.assemble_media, the output type is prores_fcpxml, and
the template is e5-prores-pcm-v1. The source build digest includes
media_pipeline.py, blender_preview.py, preview_scene.py, job_protocol.py
and fixture_worker.py, in that order. The pinned owner public key, worker,
source build, policy digest and absolute executable paths/digests come from
trusted local context, not the job.

The input_assets array must have exactly one object with source_job_id,
receipt_sha256 and manifest_sha256. The source job ID is distinct from the
E5 ID; only an E4 fixture receipt in the same private root can be used.
The signed receipt and manifest digests bind the source content. No job
can specify a path, URL, shell command, FFmpeg flag, output filename, music
asset or external XML.

| Field / limit | Allowed |
|---|---|
| width, height | 320×180, 640×360 or 1280×720 |
| frames | integer 1–120 |
| fps | integer 24 |
| audio | synthetic_pulse only |
| video | ProRes 422 Standard, yuv422p10le |
| audio encoding | PCM s16le, stereo, 48 kHz |
| timeout_ms | integer 1–600000 |
| scratch_bytes | integer 1–5 GiB |
| output_bytes | integer 1–1 GiB, no larger than scratch |
| network | deny |
| provider_spend, retries | integer zero |
| approval window | at most 1800 seconds, full requested timeout must fit |

## Media and timing

At 24 fps and 48 kHz there are exactly 2000 PCM sample frames per video
frame per channel. A 120-frame sequence is exactly five seconds and
240000 sample frames per channel. No shortening, padding by FFmpeg,
resampling of external inputs or floating-point timestamp approximation
is permitted. FFmpeg receives a fixed argument vector, image2 and WAV
inputs, file-only input protocol allowlists, explicit stream mapping and
ProRes/PCM output. FFprobe counts decoded video frames and reports exact
stream time bases, durations and start timestamps. The adapter rejects
anything other than the two expected streams, matching resolution,
codec/profile, pixel format, 24 fps, zero start, 48 kHz stereo and exact
rational audio/video duration. The real smoke test also compares decoded
MOV PCM bytes to the staged WAV.

The conversion requests a BT.709 matrix with limited YUV range, writes
MOV color metadata and requires FFprobe to report the BT.709 matrix.
This is not a calibrated color-management or transfer-function pipeline;
visual consistency, primaries/transfer metadata and grading on the actual
Blender/FCP stack remain to be verified.

FCPXML 1.10 contains a custom format, local original-media file URL and
one asset-clip in a project sequence, with rational 1/24-second frame
duration and exact clip duration. XML is constructed with ElementTree;
no external XML is parsed or imported. The MOV reference is an absolute
private local URI and must be relinked if files move. The document is
syntactically tested against the expected structure and timing, not
validated against the complete Apple DTD or imported in Final Cut Pro.

References:
- https://ffmpeg.org/ffmpeg.html
- https://ffmpeg.org/ffprobe.html
- https://developer.apple.com/documentation/professional-video-applications/creating-fcpxml-documents
- https://developer.apple.com/documentation/professional-video-applications/document-type-definition

## Private execution and result

The adapter shares E2/E3/E4's per-root lock, stop latch, recovery journal
and claimed job-ID namespace. It rejects replay, revalidates the signed
job under lock and before dispatch, verifies pinned binary hashes, and
checks the control state, approval expiry, single monotonic deadline,
staging budgets and minimum 50 GiB free disk space. It runs FFmpeg and
FFprobe separately, with fixed commands, no shell, a limited environment
and private work paths. Unexpected failures latch recovery; stopped or
failed results are not released. Every claimed ID remains consumed.

Outputs stay in media-JOB_ID/ under the private fixture root, including
copied frames, synthetic WAV, preview.mov, probe.json and preview.fcpxml.
A successful fixture receipt binds the signed job and approval, upstream
receipt and manifest digests, pinned executable digests, build/policy
identity, output SHA-256 and size, FCPXML and audio digests, measured
stream metadata and elapsed time. FIXTURE_COMPLETE is not publication,
owner export or production authorization.

Limits are cooperative, not hard kernel quotas. The polling interval is
approximately 100 ms while a child runs; large filesystem operations or
hashing can delay observation. File-only protocol arguments are not OS
network isolation. Same-UID tampering, journal rollback, mutable trusted
executables/libraries, process escape or supervisor crash are not solved.
The source and executable directory chains and checkout must already
be trusted. Binary hash verification does not authenticate the complete
FFmpeg installation or OS. No production audio, rights registry, real
Carbon keys, FCP import, external crash supervision, hard memory/disk
limits, OS isolation or D3.2 restore exercise is supplied here.

## Verification

The required D1 workflow runs tests/test_e5_media_pipeline.py with the
explicit disposable-runner smoke switch AIPHAD0M_E5_CI_SMOKE=1. The test
suite uses ephemeral keys, generated PNGs and a locally constructed E4
fixture receipt. Adversarial tests substitute FFmpeg/FFprobe and use a
real bounded Python subprocess for STOP/timeout. When FFmpeg and FFprobe
are preinstalled on the runner, the real smoke test pins their measured
binary hashes for the test only and assembles three 320×180 frames,
6000 samples/channel and FCPXML; it also decodes and compares exact
audio samples. No download or installation of FFmpeg is introduced.
For this tiny disposable smoke test only, the free-space reserve is
100 MiB rather than the production-design 50 GiB. If the tools are absent,
the real smoke is explicitly skipped. The normal site test suite runs
the adversarial tests with real smoke disabled.

From the reviewed checkout with trusted dependencies already installed:

```sh
python3 -m unittest discover -s tests -p test_e5_media_pipeline.py -v
```

Local real-media smoke and actual Final Cut Pro import remain separate
owner-controlled exercises. Do not treat the CI fixture's ephemeral
approvals or measured runner hashes as production approval. E4's real
Blender test and E5's FCP import remain necessary before an end-to-end
local workflow can be claimed. A separate Carbon-reviewed D2 capability
amendment, host isolation and D3.2 are still required before real assets
or unattended operations.
