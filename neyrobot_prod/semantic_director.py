"""Semantic directing pipeline: song map + approved treatment -> line-based ScenePlan payload.

Spec «смысловая режиссура» (22.12). Runs after the user confirmed the excerpt and
approved the idea, before the paid opening frame. Text-model calls only
(shot list + one critic pass); any failure raises and the caller keeps the
previous plan, so a clip never fails because of this stage.
"""
from __future__ import annotations

from neyrobot_prod import music_video_shots as shots_mod
from neyrobot_prod import shot_review as review
from neyrobot_prod import song_map as sm
from neyrobot_prod import treatment as tr

MIN_LINES = 2  # fewer recognised lines = instrumental or unclear vocals: keep the current scheme
DIRECTOR_SYSTEM = "You are a music-video director. Return one JSON object and no prose."
EDITOR_SYSTEM = "You are a music-video editor. Return one JSON object and no prose."


def usable(song: sm.SongMap) -> bool:
    return len(song.lines) >= MIN_LINES


def vocal_start(song: sm.SongMap):
    return round(song.lines[0].start, 2) if song.lines else None


async def plan(*, song: sm.SongMap, treatment: dict, music_brief: str, video_brief: str, aspect: str,
               require_lip_sync: bool, ask, max_blocks: int):
    """Return (ScenePlan payload dict, log report without lyrics). ask(prompt, system) -> str."""
    song = sm.relabel(song, tr.labels(treatment))
    bounds = sm.block_bounds(song, max_blocks=max_blocks)
    if not bounds or len(bounds) < 3:
        raise ValueError("no line-based scene boundaries")
    start = vocal_start(song)
    blocks = shots_mod.line_blocks(song, bounds, treatment)
    raw = await ask(shots_mod.build_line_request(
        treatment=treatment, blocks=blocks, music_brief=music_brief, video_brief=video_brief,
        duration_s=song.duration, vocal_start_s=start), DIRECTOR_SYSTEM)
    shot_list = shots_mod.parse_line_shots(raw, blocks, treatment)
    spans = list(zip(bounds, bounds[1:]))
    shot_list = shots_mod.assign_performance(shot_list, spans, start, require_lip_sync)
    problems = review.apply_rules(shot_list, blocks, song, treatment)
    scores = []
    try:
        critic_raw = await ask(review.build_critic_request(shot_list, blocks, treatment), EDITOR_SYSTEM)
        scores = review.apply_critic(critic_raw, shot_list, song)
    except Exception as exc:  # the critic improves a plan; it never blocks one
        problems.append(f"critic skipped: {type(exc).__name__}")
    problems += [f"after critic: {p}" for p in review.apply_rules(shot_list, blocks, song, treatment)]
    payload = shots_mod.plan_payload(shot_list, spans, duration_s=int(round(song.duration)), aspect=aspect,
                                     vocal_start_s=start, line_cuts=True)
    report = {
        "bounds": bounds,
        "sections": [f"{s.kind}@{s.start:.1f}" for s in song.sections],
        "shots": [{"shot": i, "type": s["type"], "section": s.get("section"), "location": s.get("location_name"),
                   "lines": s.get("lyric_refs"), "cutaway_line": s.get("cutaway_line"), "mood": s.get("mood")}
                  for i, s in enumerate(shot_list, start=1)],
        "problems": problems, "scores": scores,
    }
    return payload, report
