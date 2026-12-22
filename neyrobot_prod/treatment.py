"""Director's treatment: the idea of the clip before any shot is planned.

Spec «смысловая режиссура» (22.12), step 1. One text-model request over the song
map and the user's briefs returns the idea, the hero's arc, 3-5 locations with a
meaning tied to song sections, motifs, light per section, camera language by
energy, forbidden images and the meaning + emotion of every sung line.

The user sees the idea in 2-3 lines and approves it with one button; the
recognised lyrics sit under it in a collapsed block and may be ignored.
"""
from __future__ import annotations

import html
import json
import re

from neyrobot_prod import music_mood as mm
from neyrobot_prod import song_map as sm

MAX_IDEAS = 3
MAX_LOCATIONS = 5
SECTION_KINDS = tuple(k for k in sm.KINDS if k != "instrumental")
SECTION_RU = {"intro": "вступление", "verse": "куплет", "prechorus": "перед припевом", "chorus": "припев",
              "bridge": "бридж", "outro": "финал", "instrumental": "проигрыш"}


def _text(value, limit=300) -> str:
    return " ".join(str(value or "").split())[:limit]


def build_request(song: sm.SongMap, *, music_brief: str, video_brief: str, previous: list[str] = (),
                  user_idea: str = "") -> str:
    sections = ", ".join(f"{s.kind} {s.start:.0f}-{s.end:.0f}s" for s in song.sections) or "unknown"
    avoid = ("\nIdeas already shown to the user (write a clearly DIFFERENT idea): "
             + " | ".join(_text(p, 200) for p in previous)) if previous else ""
    idea = (f"\nTHE USER'S OWN IDEA (binding: keep its places, actions, order and symbols; only lay it out over "
            f"the song and add concrete details):\n{_text(user_idea, 1500)}") if user_idea.strip() else ""
    return (
        "You are the director of a music video. Read the lyrics of the excerpt below (recognised by speech "
        "recognition, small errors are possible) and write the TREATMENT of the clip: what it is about and how "
        "each part of the song looks.\n"
        "Rules:\n"
        "- The user's VIDEO BRIEF is binding: keep every place, action, prop and person it names. Invent only what "
        "it leaves open.\n"
        "- The singer is the person from the reference photos and is the hero of every scene. No other named "
        "people, no brands, no text or captions on screen.\n"
        "- CONCRETE, not abstract. First decide the world of the song: who the hero is (role, profession, era) "
        "and where his story happens, as the lyrics and genre imply (e.g. a song about officers -> an officer's "
        "study with a flag, a memorial alley, an oath ceremony on a parade ground). Every location is a real, "
        "recognisable place with telling details and props from that world; a viewer must understand it at a "
        "glance. Never use abstract or mood-only places (\"space of memory\", \"horizon\", \"cold room\", "
        "\"void\", \"field at dawn\" without a story reason).\n"
        "- Self-check every location: if it could fit almost any song (an empty station, a wet street, a sunlit "
        "room, a hilltop at sunset), replace it with a place that belongs to THIS song's world.\n"
        "- The idea is a short STORY told in pictures: what the hero does, where, and how it changes along the "
        "song, so it can be imagined at once. Say it plainly, without abstract words.\n"
        "- Images serve the meaning and emotion of the lines inside that concrete world; do not copy every word "
        "literally. Avoid clichés (roses, rain on glass, running through a field for no reason).\n"
        "- 1-5 locations (3-4 is usual), each ONE place an AI video model can film in one take (no big crowd "
        "acting, no text, no readable signs); each location has the song sections where it appears. Every chorus "
        "uses the SAME location and the same motif.\n"
        "- The visual climax falls at the loudness peak.\n"
        f"Excerpt: {song.duration:.0f} s. Sections (from repetition and pauses, you may correct them per line): "
        f"{sections}. Loudness peak: {song.peak_s if song.peak_s is not None else 'unknown'} s. "
        f"Tempo: {song.bpm or 'unknown'} BPM.{avoid}{idea}\n"
        "Return ONE JSON object, no prose:\n"
        '{"logline_ru": "idea in one Russian sentence", "arc_ru": "the hero\'s change in one Russian sentence", '
        '"locations": [{"name": "short English id", "name_ru": "2-4 Russian words", "scene_ru": "what we see '
        'there, one short concrete Russian sentence", "look": "concrete English '
        'description of the place, light and time of day", "meaning": "what it stands for", "sections": ["verse"]}], '
        '"motifs": ["English"], "light": {"verse": "3-8 English words for this section only", "chorus": "3-8 words"}, '
        '"camera": {"low": "English", "medium": "English", "high": "English"}, "forbidden": ["English"], '
        f'"lines": [{{"id": "L1", "section": "{"|".join(SECTION_KINDS)}", "meaning": "short English", '
        f'"emotion": "{"|".join(mm.EMOTIONS)}"}}]}}\n'
        "Give an entry in lines for EVERY line id below.\n\n"
        f"LYRICS (id start-end [section] text):\n{sm.prompt_text(song)}\n\n"
        f"MUSIC BRIEF:\n{(music_brief or '').strip()[:1200]}\n\nVIDEO BRIEF:\n{(video_brief or '').strip()[:2500]}"
    )


def parse(raw: str, song: sm.SongMap) -> dict:
    match = re.search(r"\{.*\}", str(raw or ""), re.S)
    if not match:
        raise ValueError("no JSON object in treatment")
    data = json.loads(match.group(0))
    locations = []
    for item in data.get("locations") or []:
        if not isinstance(item, dict):
            continue
        name, look = _text(item.get("name"), 60), _text(item.get("look"), 300)
        if name and look:
            sections = [s for s in (item.get("sections") or []) if s in sm.KINDS]
            locations.append({"name": name, "name_ru": _text(item.get("name_ru"), 60) or name, "look": look,
                              "scene_ru": _text(item.get("scene_ru"), 200),
                              "meaning": _text(item.get("meaning"), 200), "sections": sections})
    if not locations:
        raise ValueError("treatment needs at least one location")
    locations = locations[:MAX_LOCATIONS]
    ids = {ln.id for ln in song.lines}
    lines = {}
    for item in data.get("lines") or []:
        if isinstance(item, dict) and item.get("id") in ids:
            emotion = _text(item.get("emotion"), 20).lower()
            section = _text(item.get("section"), 20).lower()
            lines[item["id"]] = {
                "section": section if section in SECTION_KINDS else "",
                "meaning": _text(item.get("meaning"), 200),
                "emotion": emotion if emotion in mm.EMOTIONS else "",
            }
    for ln in song.lines:  # every line gets an entry, even if the model skipped it
        lines.setdefault(ln.id, {"section": "", "meaning": "", "emotion": ""})

    def _map(value, keys=None):
        if not isinstance(value, dict):
            return {}
        return {k: _text(v, 200) for k, v in value.items() if (keys is None or k in keys) and _text(v)}

    logline = _text(data.get("logline_ru"), 300)
    if not logline:
        raise ValueError("treatment needs an idea")
    return {
        "logline_ru": logline, "arc_ru": _text(data.get("arc_ru"), 300),
        "locations": locations,
        "motifs": [_text(m, 120) for m in (data.get("motifs") or []) if _text(m)][:3],
        "light": {k: " ".join(v.split()[:10]).rstrip(",.;") for k, v in _map(data.get("light"), sm.KINDS).items()},
        "camera": _map(data.get("camera"), ("low", "medium", "high")),
        "forbidden": [_text(f, 120) for f in (data.get("forbidden") or []) if _text(f)][:6],
        "lines": lines,
    }


def labels(treatment: dict) -> dict:
    """Per-line section labels for song_map.relabel."""
    return {lid: v["section"] for lid, v in (treatment.get("lines") or {}).items() if v.get("section")}


def message_html(treatment: dict, song: sm.SongMap, *, variant: int) -> str:
    """Idea for approval (Telegram HTML); the lyrics are collapsed and optional to read."""
    esc = html.escape
    def _place(loc):
        parts = ", ".join(SECTION_RU[k] for k in loc.get("sections", ()) if k in SECTION_RU)
        line = f"• <b>{esc(loc['name_ru'])}</b>" + (f" ({esc(parts)})" if parts else "")
        return line + (f"\n  {esc(loc['scene_ru'])}" if loc.get("scene_ru") else "")

    places = "\n".join(_place(loc) for loc in treatment["locations"])
    lyrics = "\n".join(esc(ln.text) for ln in song.lines)
    head = "🎬 <b>Идея клипа</b>" + (f" (вариант {variant})" if variant > 1 else "")
    arc = f"\n{esc(treatment['arc_ru'])}" if treatment.get("arc_ru") else ""
    return (
        f"{head}\n{esc(treatment['logline_ru'])}{arc}\n\n📍 <b>Локации</b>\n{places}\n\n"
        f"<blockquote expandable>🎤 Как я расслышал текст (читать не обязательно):\n{lyrics}</blockquote>\n"
        "Если идея подходит, нажмите «Подходит». Можно попросить другую или написать свою. Видео пока не запускаю."
    )
