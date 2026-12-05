# F1 — macOS environment inventory

F1 records the starting point for Carbon's local deployment review. Run
`/bin/bash /path/to/AIphaD0ctrine/AIphaD0m/f1_inventory.sh` from the directory
whose filesystem and checkout you want to inspect. Use a trusted terminal
with trusted executables in PATH. Keep stdout private. This template is the
repository baseline. Fill observations in a separate private record.

| Check | Private observation |
| --- | --- |
| macOS product version, build and architecture | Pending |
| Model, chip, CPU tiers, GPU cores and physical memory | Pending |
| APFS container capacity and free space, and workspace free space | Pending |
| Python, Git, developer tools and command discovery | Pending |
| Blender and Final Cut Pro app bundle versions | Pending |
| FFmpeg and FFprobe discovery and version | Pending |
| Checkout HEAD in the selected directory | Pending |

Command discovery covers PATH and standard binary locations. App discovery
covers standard application folders and bundle names. Unavailable results
can reflect probe coverage. The virtualization flag is one signal. Confirm
that the terminal is attached to the intended Mac before interpreting its
results. Application bundle versions establish presence for F1. Exercise
rendering, Metal, encode/probe and FCPXML import under F5.

Keep machine output, private paths, and checkout details out of GitHub.
F1 needs only read-only probes and version commands. Worker activation,
key custody and real media processing require later gates.

| Gate | Pending work |
| --- | --- |
| F2 | Worker identity and OS-level isolation |
| F3 | Carbon signing identity and key custody |
| F4 | D3.2 backup and recovery exercise |
| F5 | Blender, Metal, FFmpeg/FFprobe and Final Cut Pro validation, including the three outstanding real media integration tests |
| F6 | Carbon approval of narrowly scoped production authority in the Constitution |
| F7 | First authorized, bounded real production cycle |
