"""Song map for semantic music-video directing (spec «смысловая режиссура», 22.12).

The bot cannot hear music; it reads what Whisper recognised and measures loudness.
From a verbose_json transcription of the chosen excerpt (word + segment
timestamps) and the excerpt's PCM this module builds:

* lines: sung lines with ids (L1, L2, ...), start/end and text;
* sections: verse / chorus / ... / instrumental, from repeated lines and pauses
  (the treatment step may relabel lines; `relabel` rebuilds sections);
* energy: a 0..1 loudness curve, its peak and a rough tempo;
* block_bounds: scene boundaries placed on line starts, with every section start
  being a cut, each scene 4-10 s (one location per scene).

Recognised text is never logged here: only counts and timings.
"""
from __future__ import annotations

import array
import math
import re
import subprocess
from dataclasses import dataclass, field, replace
from typing import Optional

from neyrobot_prod import edit_plan as ep

LINE_GAP_S = 0.55        # a breath this long ends a sung line
MAX_LINE_S = 6.0
MAX_LINE_WORDS = 14
SECTION_GAP_S = 1.6      # a longer pause starts a new section
INSTRUMENTAL_S = 3.0     # a pause this long is its own instrumental section
SIMILAR = 0.6            # token-set overlap that counts as a repeated line
KINDS = ("intro", "verse", "prechorus", "chorus", "bridge", "outro", "instrumental")
ENERGY_STEP_S = 0.5


@dataclass(frozen=True)
class Line:
    id: str
    start: float
    end: float
    text: str
    section: str = "verse"


@dataclass(frozen=True)
class Section:
    kind: str
    start: float
    end: float
    line_ids: tuple = ()


@dataclass(frozen=True)
class SongMap:
    duration: float
    lines: tuple = ()
    sections: tuple = ()
    energy: tuple = ()          # loudness per ENERGY_STEP_S window, 0..1
    peak_s: Optional[float] = None
    bpm: Optional[int] = None
    lyrics_corrected: bool = False

    def line(self, line_id: str) -> Optional[Line]:
        return next((ln for ln in self.lines if ln.id == line_id), None)

    def to_dict(self) -> dict:
        return {
            "duration": self.duration,
            "lines": [vars(ln) for ln in self.lines],
            "sections": [{"kind": s.kind, "start": s.start, "end": s.end, "line_ids": list(s.line_ids)}
                         for s in self.sections],
            "energy": list(self.energy), "peak_s": self.peak_s, "bpm": self.bpm,
            "lyrics_corrected": self.lyrics_corrected,
        }

    @staticmethod
    def from_dict(data: dict) -> "SongMap":
        return SongMap(
            duration=float(data["duration"]),
            lines=tuple(Line(**ln) for ln in data.get("lines") or ()),
            sections=tuple(Section(s["kind"], float(s["start"]), float(s["end"]), tuple(s.get("line_ids") or ()))
                           for s in data.get("sections") or ()),
            energy=tuple(float(x) for x in data.get("energy") or ()),
            peak_s=data.get("peak_s"), bpm=data.get("bpm"),
            lyrics_corrected=bool(data.get("lyrics_corrected")),
        )


# ---------- transcription -> lines ----------

def _items(payload, key: str) -> list[dict]:
    raw = (payload or {}).get(key) if isinstance(payload, dict) else getattr(payload, key, None)
    out = []
    for item in raw or []:
        if not isinstance(item, dict):
            item = getattr(item, "model_dump", lambda: {})() or {
                k: getattr(item, k, None) for k in ("start", "end", "word", "text")}
        try:
            start, end = float(item.get("start")), float(item.get("end"))
        except (TypeError, ValueError):
            continue
        text = " ".join(str(item.get("word") or item.get("text") or "").split())
        if text and math.isfinite(start) and math.isfinite(end) and end >= start:
            out.append({"start": start, "end": end, "text": text})
    return sorted(out, key=lambda x: x["start"])


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-zа-я0-9]+", str(text or "").lower().replace("ё", "е"))


def lines_from_payload(payload, duration_s: float) -> list[Line]:
    duration = float(duration_s)
    words = _items(payload, "words")
    segments = _items(payload, "segments")
    if not words:  # no word timing: one line per segment
        words_groups = [[s] for s in segments]
    else:
        seg_ends = sorted(s["end"] for s in segments)
        words_groups, current = [], []
        for w in words:
            if current:
                prev = current[-1]
                crosses_segment = any(prev["start"] < e <= w["start"] + 0.01 for e in seg_ends)
                if (w["start"] - prev["end"] >= LINE_GAP_S or crosses_segment
                        or w["end"] - current[0]["start"] > MAX_LINE_S or len(current) >= MAX_LINE_WORDS):
                    words_groups.append(current)
                    current = []
            current.append(w)
        if current:
            words_groups.append(current)
    lines = []
    for group in words_groups:
        start, end = max(0.0, group[0]["start"]), min(duration, group[-1]["end"])
        text = " ".join(w["text"] for w in group).strip()
        if end - start >= 0.15 and start < duration and tokens(text):
            lines.append(Line(f"L{len(lines) + 1}", round(start, 2), round(end, 2), text))
    return lines


def _similar(a: str, b: str) -> bool:
    ta, tb = set(tokens(a)), set(tokens(b))
    if len(ta) < 2 or len(tb) < 2:
        return False
    return len(ta & tb) / len(ta | tb) >= SIMILAR


def label_lines(lines: list[Line]) -> list[Line]:
    """Repeated lines are chorus, the rest verse (the treatment step may refine)."""
    out = []
    for i, ln in enumerate(lines):
        repeated = any(_similar(ln.text, other.text) for j, other in enumerate(lines) if j != i)
        out.append(replace(ln, section="chorus" if repeated else "verse"))
    # A lone line sung straight between two chorus lines belongs to that chorus.
    for i in range(1, len(out) - 1):
        prev, cur, nxt = out[i - 1], out[i], out[i + 1]
        if (cur.section == "verse" and prev.section == nxt.section == "chorus"
                and cur.start - prev.end < SECTION_GAP_S and nxt.start - cur.end < SECTION_GAP_S):
            out[i] = replace(cur, section="chorus")
    return out


def sections_from_lines(lines: list[Line], duration_s: float) -> list[Section]:
    duration = float(duration_s)
    sections: list[Section] = []
    group: list[Line] = []

    def flush():
        if group:
            sections.append(Section(group[0].section, group[0].start, group[-1].end, tuple(l.id for l in group)))

    cursor = 0.0
    for ln in lines:
        gap = ln.start - (group[-1].end if group else cursor)
        if group and (ln.section != group[-1].section or gap >= SECTION_GAP_S):
            flush()
            cursor = group[-1].end
            group = []
        if not group and ln.start - cursor >= INSTRUMENTAL_S:
            sections.append(Section("instrumental", cursor, ln.start))
        group.append(ln)
    flush()
    tail_from = lines[-1].end if lines else 0.0
    if duration - tail_from >= INSTRUMENTAL_S or not lines:
        sections.append(Section("instrumental", tail_from, duration))
    return sections


def relabel(song: SongMap, labels: dict) -> SongMap:
    """Apply per-line section labels from the treatment ({line_id: kind}); unknown kinds are ignored."""
    lines = [replace(ln, section=labels[ln.id]) if labels.get(ln.id) in KINDS and labels[ln.id] != "instrumental"
             else ln for ln in song.lines]
    return replace(song, lines=tuple(lines), sections=tuple(sections_from_lines(lines, song.duration)))


def apply_corrected_text(song: SongMap, text: str) -> SongMap:
    """User-corrected lyrics keep the recognised timings.

    One line per recognised line replaces texts one to one; otherwise the words are
    spread over the timed lines in proportion to the recognised word counts."""
    given = [" ".join(row.split()) for row in str(text or "").splitlines() if row.strip()]
    lines = list(song.lines)
    if not lines or not given:
        return song
    if len(given) == len(lines):
        new_texts = given
    else:
        words = " ".join(given).split()
        weights = [max(1, len(tokens(ln.text))) for ln in lines]
        total, new_texts, used = sum(weights), [], 0
        for i, weight in enumerate(weights):
            take = len(words) - used if i == len(lines) - 1 else max(1, round(len(words) * weight / total))
            new_texts.append(" ".join(words[used:used + take]))
            used = min(len(words), used + take)
    lines = [replace(ln, text=t or ln.text) for ln, t in zip(lines, new_texts)]
    labeled = label_lines(lines)
    return replace(song, lines=tuple(labeled), sections=tuple(sections_from_lines(labeled, song.duration)),
                   lyrics_corrected=True)


# ---------- loudness ----------

def mix_pcm(audio_bytes: bytes, ffmpeg: str = "ffmpeg", sample_rate: int = 16000) -> "array.array":
    proc = subprocess.run(
        [ffmpeg, "-v", "error", "-i", "pipe:0", "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "pipe:1"],
        input=audio_bytes, capture_output=True, check=True, timeout=120,
    )
    pcm = array.array("h")
    pcm.frombytes(proc.stdout[: len(proc.stdout) // 2 * 2])
    return pcm


def _rms_db(samples, start: int, size: int) -> float:
    chunk = samples[start:start + size]
    if not chunk:
        return -90.0
    return 20 * math.log10(math.sqrt(sum(x * x for x in chunk) / len(chunk)) / 32768 + 1e-9)


def energy_curve(samples, sample_rate: int, step_s: float = ENERGY_STEP_S) -> list[float]:
    size = max(1, int(sample_rate * step_s))
    levels = [_rms_db(samples, i, size) for i in range(0, len(samples) - size + 1, size)]
    if not levels:
        return []
    ordered = sorted(levels)
    floor, top = ordered[len(ordered) // 10], ordered[-1]
    span = max(1e-6, top - floor)
    return [round(min(1.0, max(0.0, (x - floor) / span)), 3) for x in levels]


def peak_time(energy: list[float], step_s: float = ENERGY_STEP_S) -> Optional[float]:
    if not energy:
        return None
    smooth = [sum(energy[max(0, i - 2):i + 3]) / len(energy[max(0, i - 2):i + 3]) for i in range(len(energy))]
    best = max(range(len(smooth)), key=lambda i: smooth[i])
    return round((best + 0.5) * step_s, 2)


def estimate_bpm(samples, sample_rate: int) -> Optional[int]:
    """Rough tempo from the onset envelope (autocorrelation, 70-180 BPM); None if unclear."""
    hop = max(1, sample_rate // 50)  # 20 ms frames
    env = [_rms_db(samples, i, hop) for i in range(0, len(samples) - hop + 1, hop)]
    if len(env) < 250:  # under 5 s
        return None
    onset = [max(0.0, env[i] - env[i - 1]) for i in range(1, len(env))]
    mean = sum(onset) / len(onset)
    onset = [x - mean for x in onset]
    energy0 = sum(x * x for x in onset) or 1e-9
    best_lag, best = None, 0.0
    for lag in range(int(50 * 60 / 180), int(50 * 60 / 70) + 1):
        score = sum(onset[i] * onset[i - lag] for i in range(lag, len(onset))) / energy0
        if score > best:
            best_lag, best = lag, score
    if best_lag is None or best < 0.05:
        return None
    return int(round(50 * 60 / best_lag))


def build(payload, duration_s: float, samples=None, sample_rate: int = 16000) -> SongMap:
    duration = float(duration_s)
    lines = label_lines(lines_from_payload(payload, duration))
    energy = energy_curve(samples, sample_rate) if samples is not None else []
    return SongMap(
        duration=duration, lines=tuple(lines), sections=tuple(sections_from_lines(lines, duration)),
        energy=tuple(energy), peak_s=peak_time(energy),
        bpm=estimate_bpm(samples, sample_rate) if samples is not None else None,
    )


def energy_level(song: SongMap, a: float, b: float) -> str:
    """low / medium / high loudness of [a, b) relative to the excerpt."""
    if not song.energy:
        return "medium"
    i0, i1 = int(a / ENERGY_STEP_S), max(int(a / ENERGY_STEP_S) + 1, int(math.ceil(b / ENERGY_STEP_S)))
    part = song.energy[i0:i1] or song.energy[-1:]
    level = sum(part) / len(part)
    return "high" if level >= 0.66 else "low" if level < 0.33 else "medium"


def lines_between(song: SongMap, a: float, b: float) -> list[Line]:
    return [ln for ln in song.lines if a <= (ln.start + ln.end) / 2 < b]


def section_at(song: SongMap, t: float) -> str:
    for s in song.sections:
        if s.start - 0.3 <= t < s.end + 0.3:
            return s.kind
    return "instrumental"


def prompt_text(song: SongMap) -> str:
    """Lines for an LLM prompt (not for logs)."""
    return "\n".join(f"{ln.id} {ln.start:.1f}-{ln.end:.1f}s [{ln.section}] {ln.text}" for ln in song.lines)


# ---------- scene boundaries on lines ----------

def block_bounds(song: SongMap, *, min_s: float = ep.MIN_SCENE_S, max_s: float = ep.MAX_SCENE_S,
                 target_s: float = 8.0, max_blocks: int = 9) -> Optional[list[float]]:
    """Scene boundaries [0, ..., duration]: cuts just before line starts, every section start is a cut.

    Exhaustive DP over candidate cut points; a cut inside a line is allowed only as a costly
    fallback (grid every 0.5 s). None if no plan fits (e.g. a clip shorter than min_s)."""
    duration = ep.snap(song.duration)
    if duration < min_s:
        return None
    penalty: dict[float, float] = {}

    def add(t: float, cost: float):
        t = ep.snap(t)
        if 0 < t < duration:
            penalty[t] = min(penalty.get(t, cost), cost)

    for ln in song.lines:
        add(ln.start - ep.ONSET_LEAD_S, 0.0)
        add(ln.end + 0.2, 1.5)  # right after a phrase, in its breath
    for s in song.sections:
        add(s.start - (ep.ONSET_LEAD_S if s.kind != "instrumental" else 0.0), 0.0)
    step = 0.5
    t = step
    while t < duration:
        inside_line = any(ln.start + 0.1 < t < ln.end - 0.1 for ln in song.lines)
        add(t, 25.0 if inside_line else 6.0)
        t += step
    # Missing a chorus entrance costs most, a verse less, the start of a pause least.
    section_starts = [(ep.snap(s.start), 60.0 if s.kind == "chorus" else 10.0 if s.kind == "instrumental" else 30.0)
                      for s in song.sections[1:]]
    points = [0.0] + sorted(penalty) + [duration]
    n = len(points)
    INF = float("inf")
    best = [[INF] * (max_blocks + 1) for _ in range(n)]
    back = [[-1] * (max_blocks + 1) for _ in range(n)]
    best[0][0] = 0.0
    for j in range(1, n):
        for i in range(j):
            length = points[j] - points[i]
            if length < min_s - 1e-6 or length > max_s + 1e-6:
                continue
            seg = ((length - target_s) / 2.0) ** 2 + (penalty.get(points[j], 0.0) if j < n - 1 else 0.0)
            seg += sum(cost for s, cost in section_starts if points[i] + 0.6 < s < points[j] - 0.6)
            for k in range(max_blocks):
                if best[i][k] + seg < best[j][k + 1]:
                    best[j][k + 1] = best[i][k] + seg
                    back[j][k + 1] = i
    k = min(range(1, max_blocks + 1), key=lambda c: best[n - 1][c])
    if best[n - 1][k] == INF:
        return None
    bounds, j = [duration], n - 1
    while j > 0:
        j, k = back[j][k], k - 1
        bounds.append(points[j])
    return [round(b, 4) for b in reversed(bounds)]
