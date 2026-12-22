"""Cut a location block from its main take and its insert (edit_plan decides where).

pieces = [(source_path, source_start_s, length_s), ...] are trimmed, scaled to
one canvas, set to one frame rate and joined into one mute segment of exactly
the block's length. A source shorter than its piece holds its last frame for
the missing frames (tpad), so a provider take a few frames short never shifts
the cuts that follow.
"""
from __future__ import annotations

import subprocess

FPS = 24
CANVAS = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (720, 720), "4:5": (720, 900)}


def plan_pieces(base: str, extra: str | None, block_start: float, block_end: float, window=None, split=None):
    """Pieces for one block. window = (insert_start, insert_end) for a performance block,
    split = cut time for a story block (base before it, second angle after it)."""
    length = block_end - block_start
    if extra and window:
        s, e = window
        pieces = [(base, 0.0, s - block_start), (extra, 0.0, e - s)]
        if block_end - e > 1e-6:
            pieces.append((base, e - block_start, block_end - e))
        return pieces
    if extra and split is not None:
        return [(base, 0.0, split - block_start), (extra, 0.0, block_end - split)]
    return [(base, 0.0, length)]


def compose(pieces, out_path: str, *, aspect: str = "9:16", ffmpeg: str = "ffmpeg", slow_fill_to: float = 0.0) -> str:
    """Join pieces into one mute H.264 segment. slow_fill_to > 0 stretches a single short
    piece to that length (a story block whose second angle failed: slow motion, at most 2x)."""
    width, height = CANVAS.get(aspect, CANVAS["9:16"])
    sources, graph, labels = [], [], []
    for i, (path, start, length) in enumerate(pieces):
        sources += ["-i", path]
        stretch = ""
        if slow_fill_to and len(pieces) == 1 and slow_fill_to > length:
            factor = min(2.0, slow_fill_to / max(length, 0.1))
            stretch = f",setpts={factor:.4f}*PTS"
            length = slow_fill_to
        graph.append(
            f"[{i}:v]trim=start={start:.4f},setpts=PTS-STARTPTS{stretch},"
            f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,"
            f"fps={FPS},tpad=stop_mode=clone:stop_duration=10,trim=duration={length:.4f},setpts=PTS-STARTPTS[p{i}]"
        )
        labels.append(f"[p{i}]")
    graph.append(f"{''.join(labels)}concat=n={len(labels)}:v=1:a=0,format=yuv420p[v]")
    total = sum(p[2] for p in pieces) if not slow_fill_to else max(slow_fill_to, sum(p[2] for p in pieces))
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *sources, "-filter_complex", ";".join(graph),
           "-map", "[v]", "-an", "-t", f"{total:.4f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path]
    subprocess.run(cmd, check=True, capture_output=True, timeout=300)
    return out_path
