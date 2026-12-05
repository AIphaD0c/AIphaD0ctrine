# F7 — Isolated still and PCM media runner

This runner supports a restricted first F7 candidate: a 320 × 180 PNG still,
stereo 48 kHz signed 16-bit PCM WAV, and at most 24 frames at 24 fps. The
approved assets must be named visual and audio in the signed plan. The
owner-only local asset directory holds visual.png, audio.wav and matching
visual.rights and audio.rights files. The host runner checks all four digests
against the signed plan. The approved output ID is private-review.

E4 uses real headless Blender CPU rendering. E5 uses FFmpeg to assemble a
ProRes 422 MOV with the approved PCM. E6 uses FFprobe and independent decoding
to check stream parameters, every RGB frame against the rendered still and
PCM samples against the approved WAV. It writes a local quality JSON result.
The runner creates no FCPXML, Final Cut library or publication. This scope
adds no general Blender project, shell, plug-in or script input.

The Mac launcher creates a fresh Apple Virtualization Linux VM for each stage.
It has two vCPUs, 8 GiB of RAM, no NIC, shared directories, sockets, graphics
device or disk. The host packs only the approved stage inputs into a read-only
initramfs overlay. A non-admin guest user runs media tools with a capped tmpfs.
The host validates and limits output over a serial channel, writes locally,
and returns a bounded receipt to the F7 supervisor. Stage receipt digests
are bound back to the trusted journal. STOP and deadlines remain enforced by
the supervisor. Only the owner-host driver may invoke the installed runner.

Compile VMStage.swift with the Apple toolchain and ad-hoc sign it with
virtualization.entitlements. Build the ARM64 Linux initramfs from a verified
Alpine image, the signed offline package cache for Blender/FFmpeg/Python/Pillow,
guest_init.sh as /init, and the two read-only guest Python scripts at the root.

The private runner directory contains vm-launcher, kernel, base-initramfs.gz,
host_runner.py, and media-runtime.json. The latter records launcher_sha256,
kernel_sha256, and initramfs_sha256. An owner-controlled executable wrapper
pins host_runner.py and the media-runtime.json digest, then invokes host_runner.py
with its private directory and config digest. Pin the wrapper in the
supervisor's production-toolchain.json. Keep assets and private-review in
the same owner-only directory and start with empty directories.

The separately reviewed policy and signed F7 plan govern activation.
Local installation, test results and a matching runner manifest do not
grant a production RUN lease.
