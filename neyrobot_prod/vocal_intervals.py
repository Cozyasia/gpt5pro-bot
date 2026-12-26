"""Vocal activity intervals for lip-sync on an uploaded song.

Whisper word timestamps miss many sung words, so lips stayed closed while the
singer was audibly singing. This module builds the intervals from:

1. Whisper words AND segments (phrases, which cover held notes);
2. an energy check in the voice band (300-3400 Hz) that adds spans the
   transcript clearly missed.

Short gaps inside a phrase are merged and every interval gets a small pad, so
the mouth starts with the sound. Only timestamps are handled here; audio
content and lyrics are never logged.
"""
from __future__ import annotations

import array
import math
import subprocess
from typing import Iterable

PHRASE_GAP_S = 1.0     # pauses shorter than this stay inside one sung phrase
PAD_S = 0.15           # lead-in / tail so lips move with the first syllable
MIN_INTERVAL_S = 0.3
FRAME_S = 0.05
ENERGY_GAP_S = 0.5
EXTRA_MIN_S = 0.5      # voiced span missing from the transcript is added when this long


def merge_intervals(intervals: Iterable, duration_s: float, gap_s: float = PHRASE_GAP_S,
                    pad_s: float = PAD_S, min_len_s: float = MIN_INTERVAL_S) -> list[tuple[float, float]]:
    duration = max(0.0, float(duration_s or 0.0))
    spans = []
    for item in intervals or []:
        try:
            left, right = float(item[0]), float(item[1])
        except (TypeError, ValueError, IndexError):
            continue
        if not (math.isfinite(left) and math.isfinite(right)) or right <= left:
            continue
        spans.append((max(0.0, left - pad_s), min(duration, right + pad_s)))
    merged: list[list[float]] = []
    for left, right in sorted(spans):
        if merged and left - merged[-1][1] <= gap_s:
            merged[-1][1] = max(merged[-1][1], right)
        else:
            merged.append([left, right])
    return [(round(a, 3), round(b, 3)) for a, b in merged if b - a >= min_len_s]


def coverage(intervals: Iterable, duration_s: float) -> float:
    total = sum(max(0.0, float(b) - float(a)) for a, b in intervals or [])
    return 0.0 if duration_s <= 0 else min(1.0, total / float(duration_s))


def overlap_seconds(a: Iterable, b: Iterable) -> float:
    return sum(max(0.0, min(r1, r2) - max(l1, l2)) for l1, r1 in a for l2, r2 in b)


def transcript_spans(payload, duration_s: float) -> list[tuple[float, float]]:
    """Word and segment spans (text must be non-empty) from a verbose_json payload."""
    duration = float(duration_s or 0.0)
    spans: list[tuple[float, float]] = []
    for key in ("words", "segments"):
        for item in (payload or {}).get(key) or []:
            if not isinstance(item, dict):
                item = getattr(item, "model_dump", lambda: {})() or {
                    k: getattr(item, k, None) for k in ("start", "end", "word", "text")
                }
            text = str(item.get("word") or item.get("text") or "").strip()
            try:
                left, right = float(item.get("start")), float(item.get("end"))
            except (TypeError, ValueError):
                continue
            if text and right > left and left < duration:
                spans.append((max(0.0, left), min(duration, right)))
    return spans


def transcript_text(payload) -> str:
    """Plain recognised text (used only for mood analysis, never logged)."""
    text = (payload or {}).get("text") if isinstance(payload, dict) else getattr(payload, "text", "")
    return " ".join(str(text or "").split())


def energy_spans(samples: "array.array", sample_rate: int, duration_s: float) -> list[tuple[float, float]]:
    """Frames where the voice band is clearly above the fragment's own floor."""
    frame = max(1, int(sample_rate * FRAME_S))
    levels = []
    for i in range(0, len(samples) - frame + 1, frame):
        chunk = samples[i:i + frame]
        rms = math.sqrt(sum(x * x for x in chunk) / frame)
        levels.append(20 * math.log10(rms / 32768 + 1e-9))
    if not levels:
        return []
    ordered = sorted(levels)
    floor, peak = ordered[len(ordered) // 5], ordered[-1]
    if peak - floor < 6:  # flat fragment: no reliable contrast, add nothing
        return []
    threshold = max(floor + 0.3 * (peak - floor), peak - 20)
    active = [(i * FRAME_S, (i + 1) * FRAME_S) for i, level in enumerate(levels) if level >= threshold]
    return merge_intervals(active, duration_s, gap_s=ENERGY_GAP_S, pad_s=0.0, min_len_s=MIN_INTERVAL_S)


def voice_band_pcm(audio_bytes: bytes, ffmpeg: str = "ffmpeg", sample_rate: int = 16000) -> "array.array":
    proc = subprocess.run(
        [ffmpeg, "-v", "error", "-i", "pipe:0", "-af", "highpass=f=300,lowpass=f=3400",
         "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "pipe:1"],
        input=audio_bytes, capture_output=True, check=True, timeout=120,
    )
    pcm = array.array("h")
    pcm.frombytes(proc.stdout[: len(proc.stdout) // 2 * 2])
    return pcm


def combine(transcript: list, energy: list, duration_s: float) -> tuple[list[tuple[float, float]], str]:
    """Return final intervals and which source decided them (for the log).

    Transcript phrases are always kept. A voiced span (energy) that the
    transcript does not cover is added when at least EXTRA_MIN_S long: a
    missed sung line is worse than lips moving through a short fill.
    """
    phrases = merge_intervals(transcript, duration_s)
    if not energy:
        return phrases, "transcript"
    if not phrases:
        return merge_intervals(energy, duration_s), "energy"
    extra = []
    for left, right in energy:
        uncovered = (right - left) - overlap_seconds([(left, right)], phrases)
        if uncovered >= EXTRA_MIN_S:
            extra.append((left, right))
    if not extra:
        return phrases, "transcript"
    return merge_intervals(list(phrases) + extra, duration_s), "transcript+energy"
