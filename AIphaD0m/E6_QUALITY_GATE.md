# E6 — Independent Quality Gate v0.1

Synthetic, offline development fixture only. D2 local_worker remains empty.
No production execution, private-media ingestion, export, publishing or
Final Cut Pro access is granted. No owner key or Mac configuration is created.

## Independent inspection

E6 requires a separately signed quality job, not an E5 success flag.
It re-reads the exact E5 receipt and linked E4 receipt from the trusted
private journal; the E6 signature binds the E5 receipt digest, which binds
the E4 receipt and manifest. Source and copied PNG sets, names, SHA-256
digests, byte counts, dimensions and decoding are checked independently.
WAV, MOV and FCPXML hashes must match the E5 receipt. The E5 metadata must
match the expected contract. The verified MOV is copied into fresh private
scratch; no source media is modified.

E6 measures separately pinned FFmpeg/FFprobe executable hashes and invokes
three fixed, non-shell commands: re-probe the MOV, decode RGB24 video, and
decode stereo PCM. It does not trust E5's saved probe JSON or reuse its
metadata validator. The re-probe requires exactly two streams, ProRes 422
Standard, YUV422P10, BT.709 matrix, 24 fps, exact frame count and geometry,
PCM s16le stereo 48 kHz, zero start and equal exact rational stream durations.
Raw decoded lengths must match the expected frame and audio sample counts.

Each decoded RGB frame is compared with the corresponding original E4 PNG
using mean absolute per-channel pixel error (MAE, 0–255). ProRes is lossy;
pixel identity is not required. The initial limits are intentionally
conservative synthetic-fixture engineering choices, not calibrated artistic
or broadcast acceptance standards:

| Check | Decision |
|---|---|
| Source receipt, copied frames, movie, WAV or XML digest mismatch | QUARANTINED |
| Invalid codec, stream count, geometry, sample count or exact timing | QUARANTINED |
| Maximum frame RGB MAE above 16 | QUARANTINED |
| At least 99% of frame pixels have luma <=16 | QUARANTINED |
| Consecutive frame RGB MAE <=0.25 | REVIEW_REQUIRED |
| Consecutive frame RGB MAE >=80 | REVIEW_REQUIRED |
| PCM differs from staged WAV or independently generated exact pulse | QUARANTINED |
| Clipping or complete silence | QUARANTINED |
| FCPXML differs from closed local single-clip structure | QUARANTINED |
| All technical checks pass, no warnings | REVIEW_READY |

E6 compares decoded PCM bytes with both the source WAV and an independently
reconstructed E5 pulse (480 samples of quiet square pulse, 1520 silent samples
per video frame/channel). It reports per-channel peak, RMS dBFS, nonzero
sample frames, channel balance and decoded PCM digest. This confirms exact
fixture sample alignment; it does not measure subjective lip sync, musical
quality, LUFS or arbitrary WAVs. The video gate records decoded RGB hash,
maximum source MAE, black frames, near-static and large transitions.
A still scene or a hard cut can be intentional: warnings demand human
review rather than automatic repair. One frame cannot establish motion.
Luma and MAE are simple heuristics, not semantic quality, PSNR or perceptual
color calibration. Thresholds require later validation on real footage.

FCPXML is parsed only after matching the fixed declaration and local DOCTYPE;
other declarations/processing instructions are refused. Exact closed node
sets and attributes, media URI, resolution, resource references and rational
frame/clip duration must agree with the original private MOV. No external
XML or media path is accepted from a job. Full Apple DTD and actual FCP import
are still unverified.

## Signed contract and supervision

The E6 operation is fixture.inspect_quality with output_type quality_report.
Use E3's closed job fields plus ffmpeg_sha256 and ffprobe_sha256. The single
input_assets object has media_job_id and receipt_sha256; the media ID must
differ from the E6 ID. Width, height, frames and fps are the only parameters:
320×180, 640×360 or 1280×720, 1–120 frames, 24 fps. Limits are timeout_ms
(1–600000), scratch_bytes (1–2 GiB), network deny, provider_spend and retries
integer zero. The template ID is e6-synthetic-quality-v1 and template hash
is the exact sorted compact JSON digest of the fixed RULES mapping.

Detached Ed25519 approval kind quality-approval uses the separate ASCII
domain AIphaD0m/E6/quality-approval/v1 followed by a zero byte and exact
approval bytes. E3/E4/E5 signatures cannot authorize E6. The maximum lease
is 30 minutes and must accommodate the full requested timeout. The
independently trusted local context pins owner public key, worker, policy,
source-build and executable digests, and revocation snapshots. The source
build hash includes quality_gate.py, media_pipeline.py, blender_preview.py,
preview_scene.py, job_protocol.py and fixture_worker.py in fixed order with
the E6 source-build domain. Source/binary hashes are not host attestation.

E6 shares E2's private-root lock, STOP latch and claimed-job namespace.
It checks approval under lock and before dispatch, checks STOP, expiry and
monotonic deadline during decoding and inspection, verifies the source
again before its report and terminates the child group on cancellation or
error. It reserves scratch for the copied MOV and bounded decoded data;
polling is approximately 100 ms while children run. No retry or release.
The 50 GiB free disk reserve remains a design prerequisite. As with E4/E5,
resource checks are cooperative rather than hard kernel quotas; fixed
file-only input protocol flags are not OS egress isolation.

## Decisions and evidence

Success produces private quality.json and quality.txt with report digests in
the E2-compatible terminal journal (FIXTURE_COMPLETE). The journal must also
contain the explicit quality decision: REVIEW_READY or REVIEW_REQUIRED.
A candidate report without a matching successful terminal journal must
never be promoted. Failure/cancellation after job claim writes QUARANTINED with a fixed
reason in the private job journal; no successful report is promoted.
Malformed existing journals are blocked earlier by E2 recovery: STOP is
latched, no E6 job is claimed, and no decoder is launched.
Reports bind the source movie, audio, XML, E4/E5 receipt and manifest hashes,
rules digest and measured results. They always mark publication_authorized
false; artistic review and release are Carbon's separate decisions.
A quality report is not a signature, approval or permission token.

## Tests and unresolved host work

The required D1 workflow and full site unit suite run
tests/test_e6_quality_gate.py. Standard tests generate synthetic PNGs, local
E4/E5 fixture receipts and ephemeral approval keys. Decode test doubles
exercise checks on actual RGB/PCM bytes, and a real bounded Python child
tests cancellation/timeouts. The optional tiny codec smoke test builds a
real MOV using the fixed E5 encode command and validates it using the E6
decode adapter; it uses only preinstalled FFmpeg/FFprobe. The D1 step opts
in via AIPHAD0M_E6_CI_SMOKE=1; if tools are absent it skips explicitly.
No tool download or new Python dependency is introduced. The smoke lowers
the free-space reserve to 100 MiB only in its disposable test root.

For an approved checkout with trusted dependencies already installed:

```sh
python3 -m unittest discover -s tests -p test_e6_quality_gate.py -v
```

Actual Blender, integrated real E5/E6 media on the local Mac, FCP import,
OS network/account isolation, hard memory and disk limits, independent
crash supervision, key custody, rights registry, D3.2 and a separate
Carbon-reviewed capability amendment remain prerequisites for production.
The same-UID private test harness and per-root journal are not robust
against hostile local code, mutable trusted executables or journal rollback.
No production or end-to-end local readiness is claimed.
