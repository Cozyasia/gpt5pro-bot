"""Edit decisions for music videos: cuts land on the song's phrases, not on a timer.

Spec "music video at production level" (22.12), rules 1-4. The 60 s staging
clip cut every 10 s regardless of the vocal and held one AI take for 10 s,
which drifted and morphed. Here, from the fine vocal energy spans of the
clip (vocal_intervals.energy_spans on the separated voice):

* cut_points: where an editor would cut - just before a sung phrase starts,
  or in an instrumental gap;
* retime_bounds: scene boundaries (each scene = one location, at most 10 s)
  move to the nearest cut point, so the hard cut between locations lands on
  a phrase;
* cutaway_window: inside a performance scene, one story insert (same
  location, lips closed) over a middle phrase; the avatar take keeps running
  underneath, so the singer is back in sync after the insert;
* story_split: a story scene longer than 5 s becomes two 5 s angles cut on a
  phrase, instead of one 10 s take (same Kling price, no drift).

Everything is snapped to the frame grid so segment lengths add up exactly.
"""
from __future__ import annotations

FPS = 24
ONSET_LEAD_S = 0.12      # cut slightly before the first syllable, as editors do
MIN_GAP_S = 0.3          # shorter breaths stay inside one phrase
STORY_TAKE_S = 5.0       # one Kling 3.0 render billed at 5 s
MIN_SCENE_S = 4.0
MAX_SCENE_S = 10.0
SEARCH_S = 2.5


def snap(t: float) -> float:
    return round(float(t) * FPS) / FPS


def cut_points(spans, duration_s: float) -> list[float]:
    """Frame-snapped cut candidates, ascending, strictly inside (0, duration)."""
    spans = sorted((float(a), float(b)) for a, b in spans if float(b) > float(a))
    points = []
    prev_end = 0.0
    for a, b in spans:
        if a - prev_end >= MIN_GAP_S:
            points.append(max(prev_end, a - ONSET_LEAD_S))
        prev_end = max(prev_end, b)
    if spans and duration_s - prev_end >= MIN_GAP_S + 1.0:  # instrumental tail: cut where the voice stops
        points.append(prev_end + 0.2)
    out = []
    for p in points:
        p = snap(p)
        if 0.0 < p < duration_s and (not out or p - out[-1] >= 1.0):
            out.append(p)
    return out


def retime_bounds(bounds, cuts, duration_s: float) -> list[float]:
    """Move internal scene boundaries onto cut points (each within 2.5 s of the original).

    Exhaustive over the few candidates per boundary: prefers real cut points, then the
    smallest shift; every scene stays within [min, 10] s, where min is 4 s or the shortest
    original scene. Falls back to the original (frame-snapped) boundaries when nothing fits.
    """
    bounds = [float(b) for b in bounds]
    edges = [0.0, *bounds, float(duration_s)]
    min_len = min(MIN_SCENE_S, min(b - a for a, b in zip(edges, edges[1:])))
    options = []
    for b in bounds:
        near = [(0.0 if True else 1.0, c) for c in cuts if abs(c - b) <= SEARCH_S]
        opts = [(0.1 * abs(c - b), c) for _, c in near] + [(1.0, snap(b))]
        options.append(opts)
    best = {0.0: (0.0, [])}  # end of the previous scene -> (cost, chosen bounds)
    for opts in options:
        nxt = {}
        for prev, (cost, chosen) in best.items():
            for penalty, c in opts:
                if not (min_len - 1e-6 <= c - prev <= MAX_SCENE_S + 1e-6):
                    continue
                total = cost + penalty
                if c not in nxt or total < nxt[c][0]:
                    nxt[c] = (total, chosen + [c])
        best = nxt
        if not best:
            return [snap(b) for b in bounds]
    finals = [(cost, chosen) for prev, (cost, chosen) in best.items()
              if min_len - 1e-6 <= float(duration_s) - prev <= MAX_SCENE_S + 1e-6]
    if not finals:
        return [snap(b) for b in bounds]
    return min(finals, key=lambda item: item[0])[1]


def cutaway_window(start_s: float, end_s: float, cuts, min_head: float = 2.5, min_tail: float = 2.0,
                   min_len: float = 1.8, max_len: float = STORY_TAKE_S, prefer_s=None):
    """(insert_start, insert_end) in clip time over a phrase, or None.

    The insert either sits between two phrases inside the scene (the performance resumes
    after it) or runs to the scene's end (the scene closes on the story beat).
    prefer_s: the start of the line the insert illustrates (semantic plan); the insert
    starts as close to it as the constraints allow.
    """
    starts = [c for c in cuts if start_s + min_head <= c <= end_s - min_len]
    best = None
    for s in starts:
        ends = [c for c in cuts if s < c <= end_s - min_tail] + [end_s]
        for e in ends:
            length = e - s
            if not (min_len <= length <= max_len):
                continue
            to_end = abs(e - end_s) < 1e-6
            if prefer_s is not None:
                score = abs(s - float(prefer_s)) + (0.2 if to_end else 0.0)
            else:
                score = abs((s + e) / 2 - (start_s + end_s) / 2) + (0.5 if to_end else 0.0)
            if best is None or score < best[0]:
                best = (score, s, e)
    return (best[1], best[2]) if best else None


def story_split(start_s: float, end_s: float, cuts):
    """Cut point for a story scene longer than one 5 s take, or None when one take covers it."""
    length = end_s - start_s
    if length <= STORY_TAKE_S + 1e-6:
        return None
    lo = max(start_s + 2.0, end_s - STORY_TAKE_S)
    hi = min(start_s + STORY_TAKE_S, end_s - 2.0)
    if lo > hi:
        return None
    inside = [c for c in cuts if lo <= c <= hi]
    middle = (start_s + end_s) / 2
    if inside:
        return min(inside, key=lambda c: abs(c - middle))
    return snap(min(max(middle, lo), hi))


def describe(bounds, duration_s: float) -> str:
    edges = [0.0, *bounds, float(duration_s)]
    return " ".join(f"{b - a:.2f}" for a, b in zip(edges, edges[1:]))
