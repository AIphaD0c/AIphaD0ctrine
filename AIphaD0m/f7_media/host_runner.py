"""One isolated still/PCM stage. Called by the pinned F7 host driver."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

ARTIFACTS = {"E4": "frame.png", "E5": "preview.mov", "E6": "quality.json"}
TRANSFER_MAX = 20 * 1024**2
CONSOLE_MAX = 30 * 1024**2


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def private_directory(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o700, "unsafe_media_directory")


def read(path, maximum, expected=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and info.st_nlink == 1 and 0 < info.st_size <= maximum
                and stat.S_IMODE(info.st_mode) in (0o500, 0o600, 0o700), "unsafe_media_input")
        data = stream.read(maximum + 1)
    require(0 < len(data) <= maximum and (expected is None or digest(data) == expected),
            "media_input_digest_mismatch")
    return data


def pinned_file(root, name, maximum, expected):
    filepath = root / name
    # Images may be large. Hash in fixed-size chunks without copying into memory.
    fd = os.open(filepath, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and info.st_nlink == 1 and 0 < info.st_size <= maximum
                and stat.S_IMODE(info.st_mode) in (0o500, 0o600, 0o700), "unsafe_media_runtime")
        sha = hashlib.sha256()
        for block in iter(lambda: stream.read(1024**2), b""):
            sha.update(block)
    require(sha.hexdigest() == expected, "media_runtime_digest_mismatch")
    return filepath


def extract_receipt(console):
    result = bytearray()
    done = False
    with console.open("rb") as stream:
        for line in stream:
            line = line.rstrip(b"\r\n")
            if line == b"F7_RESULT_READY":
                require(not done, "duplicate_media_terminator")
                done = True
            elif line.startswith(b"F7_DATA "):
                require(not done and len(line) <= 248, "invalid_media_chunk")
                result.extend(base64.b64decode(line[8:], validate=True))
                require(len(result) <= TRANSFER_MAX, "media_transfer_too_large")
    require(done and result, "isolated_runner_did_not_return_media")
    return bytes(result)


def run_guest(runtime, boot, base_image, job, scratch):
    overlay = scratch / "overlay.cpio.gz"
    names = [str(file.relative_to(scratch)) for file in sorted(job.iterdir())]
    with overlay.open("wb") as stream:
        subprocess.run(["/usr/bin/cpio", "-o", "--format", "newc", "--owner", "0:0", "-z"],
                       cwd=scratch, input=("\n".join(["job", *names]) + "\n").encode(),
                       stdout=stream, stderr=subprocess.DEVNULL, check=True, timeout=5)
    image = scratch / "job-initramfs.gz"
    with image.open("wb") as output:
        for part in (base_image, overlay):
            with part.open("rb") as source:
                shutil.copyfileobj(source, output, 1024**2)
    console = scratch / "console.log"
    child = subprocess.Popen([str(runtime), str(boot), str(image), str(console)],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, env={})
    try:
        until = time.monotonic() + 75
        while child.poll() is None:
            require(time.monotonic() < until, "isolated_runner_timed_out")
            if console.exists():
                require(console.stat().st_size <= CONSOLE_MAX, "isolated_console_too_large")
            time.sleep(0.1)
        require(child.returncode == 0 and console.stat().st_size <= CONSOLE_MAX, "isolated_runner_failed")
        return extract_receipt(console)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)


def prior(cycle, stage, expected_receipt=None):
    record = json.loads(read(cycle / (stage + ".json"), 4096))
    require(expected_receipt is None or digest(encode(record)) == expected_receipt,
            "media_predecessor_receipt_mismatch")
    return read(cycle / ARTIFACTS[stage], TRANSFER_MAX, record["result_sha256"])


def main(root, config_sha):
    os.umask(0o077)
    private_directory(root)
    config = json.loads(read(root / "media-runtime.json", 4096, config_sha))
    request = json.loads(sys.stdin.buffer.read(32_769))
    stage = request["stage"]
    plan = json.loads(bytes.fromhex(request["plan_bundle_hex"][0]))
    stage_bytes = bytes.fromhex(request["stage_bundle_hex"][0])
    approval = json.loads(stage_bytes)
    cycle_id = plan["cycle_id"]
    require(stage in ARTIFACTS and stage == approval["stage"]
            and re.fullmatch(r"[a-f0-9]{32}", cycle_id) and approval["cycle_id"] == cycle_id,
            "invalid_isolated_stage_binding")
    parameters = plan["parameters"]
    width, height, frames = (parameters[key] for key in ("width", "height", "frames"))
    require((width, height) == (320, 180) and parameters["fps"] == 24
            and type(frames) is int and 1 <= frames <= 24, "unsupported_isolated_preview_geometry")
    entries = {item["asset_id"]: item for item in plan["assets"]}
    require(len(plan["assets"]) == 2 and entries.keys() == {"visual", "audio"}, "unsupported_media_asset_set")
    inbox = root / "assets"
    output = root / "private-review"
    private_directory(inbox)
    private_directory(output)
    require(plan["output_id"] == "private-review", "unsupported_output_id")
    cycle = output / cycle_id
    if stage == "E4":
        cycle.mkdir(mode=0o700)
    private_directory(cycle)

    for name in entries:
        read(inbox / (name + ".rights"), 65_536, entries[name]["rights_sha256"])
    source = read(inbox / "visual.png", 1024**2, entries["visual"]["sha256"])
    audio = read(inbox / "audio.wav", 512 * 1024, entries["audio"]["sha256"])
    runtime = pinned_file(root, "vm-launcher", 2 * 1024**2, config["launcher_sha256"])
    boot = pinned_file(root, "kernel", 128 * 1024**2, config["kernel_sha256"])
    image = pinned_file(root, "base-initramfs.gz", 1024**3, config["initramfs_sha256"])

    spec = next(item for item in plan["stages"] if item["stage"] == stage)
    scratch_bytes = spec["scratch_bytes"]
    require(type(scratch_bytes) is int and 4096 <= scratch_bytes <= 5 * 1024**3
            and scratch_bytes % 4096 == 0, "unsupported_media_scratch_budget")
    with tempfile.TemporaryDirectory(dir=root, prefix="stage-") as directory:
        scratch = Path(directory)
        job = scratch / "job"
        job.mkdir(mode=0o755)
        job.chmod(0o755)

        inputs = {"request.json": encode({"stage": stage, "width": width,
                                         "height": height, "frames": frames, "scratch_bytes": scratch_bytes})}
        if stage == "E4":
            inputs.update({"image.png": source})
        else:
            inputs.update({"audio.wav": audio, "frame.png": prior(
                cycle, "E4", approval["predecessor_receipt_sha256"] if stage == "E5" else None)})
        if stage == "E6":
            inputs["preview.mov"] = prior(cycle, "E5", approval["predecessor_receipt_sha256"])
        for name, value in inputs.items():
            path = job / name
            path.write_bytes(value)
            path.chmod(0o444)
        result = run_guest(runtime, boot, image, job, scratch)
    require(0 < len(result) <= (4096 if stage == "E6" else spec["output_bytes"]),
            "media_output_budget_exceeded")
    receipt = {"schema_version": 1, "stage": stage, "job_id": approval["job_id"],
               "result_sha256": digest(result)}
    for name, value in ((ARTIFACTS[stage], result),
                        (stage + ".json", encode({**receipt, "stage_sha256": digest(stage_bytes)}))):
        with (cycle / name).open("xb") as file:
            file.write(value)
            file.flush()
            os.fsync(file.fileno())
    print(encode(receipt).decode(), flush=True)


if __name__ == "__main__":
    try:
        main(Path(sys.argv[1]), sys.argv[2])
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
