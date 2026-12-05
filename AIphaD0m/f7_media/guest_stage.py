"""Run one typed F7 still/PCM stage inside a disposable offline guest."""
import base64
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import subprocess
import wave

from PIL import Image, ImageChops, ImageStat

JOB = Path("/job")
SCRATCH = Path("/scratch")
TOOLS = {name: "/usr/bin/" + name for name in ("blender", "ffmpeg", "ffprobe")}
MAX_ARTIFACT = 20 * 1024**2


def command(tool, args, *, capture=False):
    return subprocess.run(
        [TOOLS[tool], *args], cwd=SCRATCH, stdin=subprocess.DEVNULL, check=True,
        stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, timeout=60, env={"HOME": str(SCRATCH), "LC_ALL": "C"},
    ).stdout


def audio_samples(path, frames):
    with wave.open(str(path), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()) != (2, 2, 48000, 2000 * frames):
            raise ValueError("PCM WAV does not fit the approved 24 fps duration")
        return wav.readframes(wav.getnframes())


def execute(stage, width, height, frames):
    frame = JOB / "frame.png"
    audio = JOB / "audio.wav"
    movie = JOB / "preview.mov"
    if stage == "E4":
        with Image.open(JOB / "image.png", formats=["PNG"]) as source:
            if source.size != (width, height) or getattr(source, "n_frames", 1) != 1:
                raise ValueError("Still dimensions do not match the approved plan")
            source.convert("RGB").save(SCRATCH / "normalized.png")
        command("blender", ["--background", "--factory-startup", "--disable-autoexec",
                            "--python-exit-code", "1", "--python", "/render_still.py",
                            "--", str(width), str(height)])
        return SCRATCH / "frame.png"
    if stage == "E5":
        audio_samples(audio, frames)
        command("ffmpeg", ["-nostdin", "-v", "error", "-protocol_whitelist", "file",
                           "-loop", "1", "-framerate", "24", "-i", str(frame),
                           "-protocol_whitelist", "file", "-i", str(audio),
                           "-frames:v", str(frames), "-c:v", "prores_ks", "-profile:v", "2",
                           "-pix_fmt", "yuv422p10le", "-colorspace", "bt709",
                           "-color_primaries", "bt709", "-color_trc", "bt709",
                           "-c:a", "pcm_s16le", str(SCRATCH / "preview.mov")])
        return SCRATCH / "preview.mov"
    if stage != "E6":
        raise ValueError("Unknown stage")
    probe = json.loads(command("ffprobe", ["-v", "error", "-protocol_whitelist", "file",
                                          "-count_frames", "-show_streams", "-of", "json", str(movie)],
                               capture=True))
    video, sound = probe["streams"]
    if not (video["codec_name"] == "prores" and video["pix_fmt"] == "yuv422p10le"
            and video["width"] == width and video["height"] == height
            and Fraction(video["avg_frame_rate"]) == 24 and int(video["nb_read_frames"]) == frames
            and Fraction(video["time_base"]) * int(video["duration_ts"]) == Fraction(frames, 24)
            and sound["codec_name"] == "pcm_s16le" and int(sound["sample_rate"]) == 48000
            and sound["channels"] == 2):
        raise ValueError("Unexpected media stream properties")
    decoded_audio = command("ffmpeg", ["-nostdin", "-v", "error", "-protocol_whitelist", "file",
                                       "-i", str(movie), "-map", "0:a:0", "-f", "s16le", "-"],
                            capture=True)
    if decoded_audio != audio_samples(audio, frames):
        raise ValueError("Decoded audio differs from approved WAV")
    decoded_frames = command("ffmpeg", ["-nostdin", "-v", "error", "-protocol_whitelist", "file",
                                        "-i", str(movie), "-map", "0:v:0", "-pix_fmt", "rgb24",
                                        "-f", "rawvideo", "-"], capture=True)
    pixels = width * height * 3
    if len(decoded_frames) != pixels * frames:
        raise ValueError("Unexpected decoded frame count")
    with Image.open(frame) as source:
        expected = source.convert("RGB")
    for start in range(0, len(decoded_frames), pixels):
        actual = Image.frombytes("RGB", (width, height), decoded_frames[start:start + pixels])
        difference = ImageStat.Stat(ImageChops.difference(expected, actual))
        if max(difference.mean) > 16:
            raise ValueError("ProRes visual difference exceeds threshold")
    report = SCRATCH / "quality.json"
    report.write_text(json.dumps({"state": "REVIEW_READY", "frames": frames, "fps": 24,
                                  "width": width, "height": height,
                                  "movie_sha256": hashlib.sha256(movie.read_bytes()).hexdigest()}))
    return report


def main():
    job = json.loads((JOB / "request.json").read_bytes())
    width, height, frames = job["width"], job["height"], job["frames"]
    if (width, height) != (320, 180) or type(frames) is not int or not 1 <= frames <= 24:
        raise ValueError("This runner supports 320 × 180 still/PCM previews up to 24 frames")
    result = execute(job["stage"], width, height, frames)
    if not 1 <= result.stat().st_size <= MAX_ARTIFACT:
        raise ValueError("Artifact exceeded the isolated runner transfer limit")
    with result.open("rb") as stream:
        while chunk := stream.read(180):
            print("F7_DATA " + base64.b64encode(chunk).decode("ascii"))
    print("F7_RESULT_READY", flush=True)


if __name__ == "__main__":
    main()
