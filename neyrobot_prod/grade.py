"""One look for the whole clip (spec rule 9): match each shot's colour balance to the first.

Avatar and Kling takes come back with different white balance and exposure,
so a cut between them read as two different films. Per segment, the mean of
each RGB channel (sampled frames) is pulled toward the first segment's means
with a gain limited to +-12%, applied by ffmpeg colorchannelmixer. Mild on
purpose: it evens out the cut without repainting the shot.
"""
from __future__ import annotations

import subprocess

import numpy as np

MAX_GAIN = 0.12


def channel_means(path: str, ffmpeg: str = "ffmpeg") -> np.ndarray:
    raw = subprocess.run(
        [ffmpeg, "-v", "error", "-i", path, "-vf", "fps=1,scale=64:112,format=rgb24", "-f", "rawvideo", "-"],
        capture_output=True, check=True, timeout=120,
    ).stdout
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.float64)
    return frames.mean(axis=0) if len(frames) else np.array([128.0, 128.0, 128.0])


def gains(reference: np.ndarray, segment: np.ndarray) -> tuple[float, float, float]:
    ratio = np.clip(reference / np.maximum(segment, 1.0), 1 - MAX_GAIN, 1 + MAX_GAIN)
    return tuple(float(round(g, 3)) for g in ratio)


def apply(path: str, out_path: str, rgb_gains, ffmpeg: str = "ffmpeg") -> str:
    r, g, b = rgb_gains
    subprocess.run(
        [ffmpeg, "-y", "-v", "error", "-i", path, "-vf", f"colorchannelmixer=rr={r}:gg={g}:bb={b}",
         "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
         "-movflags", "+faststart", out_path],
        check=True, capture_output=True, timeout=300,
    )
    return out_path


def match_to_first(paths: list[str], ffmpeg: str = "ffmpeg") -> list[str]:
    """Return graded copies (``<name>.graded.mp4``); the first segment stays as it is."""
    if len(paths) < 2:
        return list(paths)
    reference = channel_means(paths[0], ffmpeg)
    out = [paths[0]]
    for path in paths[1:]:
        g = gains(reference, channel_means(path, ffmpeg))
        if all(abs(x - 1.0) < 0.02 for x in g):
            out.append(path)
            continue
        out.append(apply(path, path.rsplit(".", 1)[0] + ".graded.mp4", g, ffmpeg))
    return out
