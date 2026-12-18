"""Validate video-only durations and detect repeated vocal-clip scenes."""
import json
import math
import subprocess


def video_duration(path, *, ffprobe="ffprobe"):
    result = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=duration", "-of", "json", str(path)],
        capture_output=True, timeout=30, check=True,
    )
    try:
        duration = float(json.loads(result.stdout)["streams"][0]["duration"])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Cannot determine video stream duration") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError("Invalid video stream duration")
    return duration


def validate_duration(path, expected, *, ffprobe="ffprobe", tolerance=0.35, exact=False):
    duration = video_duration(path, ffprobe=ffprobe)
    if duration < expected - tolerance or (exact and duration > expected + tolerance):
        raise RuntimeError(
            f"Video duration {duration:.3f}s does not match expected {expected:.3f}s"
        )
    return duration


def _sample_frames(path, *, ffmpeg):
    result = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(path), "-map", "0:v:0", "-an",
         "-vf", "fps=2,scale=64:112,format=rgb24", "-f", "rawvideo", "-"],
        capture_output=True, timeout=90, check=True,
    )
    size = 64 * 112 * 3
    if not result.stdout or len(result.stdout) % size:
        raise RuntimeError("Cannot sample video frames")
    return [result.stdout[i:i + size] for i in range(0, len(result.stdout), size)]


def validate_scene_sequence(paths, durations, *, ffmpeg="ffmpeg", ffprobe="ffprobe"):
    """Reject short scenes and near-identical whole scenes before final mux."""
    if not paths or len(paths) != len(durations):
        raise RuntimeError("Scene count does not match the approved plan")
    samples = []
    for path, duration in zip(paths, durations):
        validate_duration(path, duration, ffprobe=ffprobe)
        samples.append(_sample_frames(path, ffmpeg=ffmpeg))
    for i, first in enumerate(samples):
        for j in range(i + 1, len(samples)):
            second = samples[j]
            count = min(len(first), len(second))
            if count < 4:
                continue
            matches = 0
            for a, b in zip(first[:count], second[:count]):
                if a == b or sum(abs(x - y) for x, y in zip(a, b)) / len(a) <= 1.0:
                    matches += 1
            if matches / count >= 0.9:
                raise RuntimeError(f"Scenes {i + 1} and {j + 1} are duplicates")
