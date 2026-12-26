"""Meaning check of a line-based shot list before any paid render.

Spec «смысловая режиссура» (22.12), section 6. Two layers:

* rules (free, deterministic): every shot has lines or is a pause, a 'why' and a
  treatment location; all choruses share one location; no location three times in a
  row outside a chorus; the loudness peak is a performance or the most active story
  shot; no lyrics copied into prompts (4 words in a row); shot 1 shows the face.
  Fixable problems are fixed in place; the rest are reported for the log.
* critic: ONE text-model pass scores each shot 1-5 (meaning of its lines, not
  literal/cliché, moves the arc, filmable in one AI take) and rewrites shots under 4
  in the same answer. There is no second round.
"""
from __future__ import annotations

import json
import re

from neyrobot_prod import song_map as sm

COPY_WORDS = 4
PASS_SCORE = 4
REWRITABLE = ("action", "cutaway", "camera", "start_state", "end_state", "why")


def _words(text: str) -> list[str]:
    return sm.tokens(text)


def copied_lyrics(text: str, song: sm.SongMap) -> list[str]:
    """Runs of COPY_WORDS+ lyric words found in text."""
    words = _words(text)
    grams = {" ".join(words[i:i + COPY_WORDS]) for i in range(len(words) - COPY_WORDS + 1)}
    hits = []
    for ln in song.lines:
        lw = _words(ln.text)
        for i in range(len(lw) - COPY_WORDS + 1):
            gram = " ".join(lw[i:i + COPY_WORDS])
            if gram in grams:
                hits.append(gram)
    return hits


def _scrub(text: str, grams: list[str]) -> str:
    for gram in grams:
        pattern = r"\W+".join(re.escape(w) for w in gram.split())
        text = re.sub(pattern, "", text, flags=re.I)
    return " ".join(text.split())


def apply_rules(shots: list[dict], blocks: list[dict], song: sm.SongMap, treatment: dict) -> list[str]:
    """Fix what can be fixed in place; return the problems found (for the log, no lyrics)."""
    problems = []
    chorus_loc = next((s["location"] for s, b in zip(shots, blocks) if b["section"] == "chorus"), None)
    for i, (shot, blk) in enumerate(zip(shots, blocks), start=1):
        if blk["lines"] and not shot.get("lyric_refs"):
            shot["lyric_refs"] = [ln["id"] for ln in blk["lines"]]
            problems.append(f"shot {i}: no lyric_refs")
        if not shot.get("why"):
            problems.append(f"shot {i}: no why")
        names = {loc["name"] for loc in treatment.get("locations") or []}
        if shot.get("location_name") not in names:
            problems.append(f"shot {i}: location outside treatment")
        if blk["section"] == "chorus" and chorus_loc and shot["location"] != chorus_loc:
            shot["location"] = chorus_loc
            problems.append(f"shot {i}: chorus moved to the chorus location")
        for field in ("action", "cutaway", "location", "start_state", "end_state"):
            grams = copied_lyrics(shot.get(field, ""), song)
            if grams:
                shot[field] = _scrub(shot[field], grams)
                problems.append(f"shot {i}: lyrics removed from {field}")
    locations = treatment.get("locations") or []
    for i in range(2, len(shots)):
        trio = shots[i - 2:i + 1]
        if (len({s.get("location_name") for s in trio}) == 1
                and not all(b["section"] == "chorus" for b in blocks[i - 2:i + 1])):
            # Three shots in one room looked monotone (staging 23.12): the middle non-chorus shot moves to
            # another treatment location, preferring one its neighbours do not use.
            middle = i - 1 if blocks[i - 1]["section"] != "chorus" else (i if blocks[i]["section"] != "chorus" else i - 2)
            used = {s.get("location_name") for s in shots[max(0, middle - 1):middle + 2]}
            other = next((loc for loc in locations if loc["name"] not in used), None)
            if other:
                shots[middle]["location_name"], shots[middle]["location"] = other["name"], other["look"]
                problems.append(f"shot {middle + 1}: moved to {other['name']} (same location three times)")
            else:
                problems.append(f"shots {i - 1}-{i + 1}: same location three times")
    if song.peak_s is not None:
        peak = next((k for k, b in enumerate(blocks) if b["start"] <= song.peak_s < b["end"]), None)
        if peak is not None and shots[peak]["type"] != "performance" and blocks[peak]["lines"]:
            problems.append(f"shot {peak + 1}: loudness peak is not a performance shot")
    if shots and shots[0].get("face") != "visible":
        shots[0]["face"] = "visible"
        problems.append("shot 1: face made visible")
    return problems


def build_critic_request(shots: list[dict], blocks: list[dict], treatment: dict) -> str:
    rows = []
    for i, (shot, blk) in enumerate(zip(shots, blocks), start=1):
        meaning = "; ".join(f"{ln['id']}: {ln['meaning'] or '?'} ({ln['emotion'] or '?'})" for ln in blk["lines"]) or "music only"
        rows.append(json.dumps({
            "shot": i, "section": blk["section"], "lines_meaning": meaning, "type": shot["type"],
            "location": shot.get("location_name"), "action": shot["action"], "cutaway": shot.get("cutaway", ""),
            "camera": shot.get("camera", ""), "why": shot.get("why", ""),
        }, ensure_ascii=False))
    return (
        "You are the editor of a music video. Check the shot list against the approved treatment and the meaning "
        "of each shot's lines. Score every shot 1-5 on: hits the meaning and emotion of its lines; not a literal "
        "or cliché illustration; moves the hero's arc; filmable by an AI video model as ONE take (one action, one "
        "place, no crowd, no fine hand detail, no text). For every shot under 4, rewrite action, cutaway, camera, "
        "start_state, end_state and why in English, same type and same location; never put lyrics into them.\n"
        f"Treatment: {treatment.get('logline_ru', '')} Arc: {treatment.get('arc_ru', '')} "
        f"Forbidden: {', '.join(treatment.get('forbidden') or ()) or 'none'}.\n"
        "Shots:\n" + "\n".join(rows) + "\n"
        'Return ONE JSON object: {"shots": [{"shot": 1, "score": 4, "issue": "short", "rewrite": null}]} where '
        'rewrite is null or {"action": "...", "cutaway": "...", "camera": "...", "start_state": "...", '
        '"end_state": "...", "why": "..."}.'
    )


def apply_critic(raw: str, shots: list[dict], song: sm.SongMap) -> list[dict]:
    """Scores per shot (for the log); rewrites shots under PASS_SCORE in place. Bad JSON changes nothing."""
    match = re.search(r"\{.*\}", str(raw or ""), re.S)
    if not match:
        return []
    try:
        items = json.loads(match.group(0)).get("shots") or []
    except (ValueError, AttributeError):
        return []
    report = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            idx, score = int(item.get("shot")) - 1, int(item.get("score"))
        except (TypeError, ValueError):
            continue
        if not 0 <= idx < len(shots):
            continue
        rewritten = False
        rewrite = item.get("rewrite")
        if score < PASS_SCORE and isinstance(rewrite, dict):
            for field in REWRITABLE:
                value = " ".join(str(rewrite.get(field) or "").split())[:400]
                if value and not copied_lyrics(value, song):
                    shots[idx][field] = value
                    rewritten = True
        report.append({"shot": idx + 1, "score": score, "rewritten": rewritten})
    return report
