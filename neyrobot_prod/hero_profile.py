"""Who the hero is, from the user's photo (spec v3 «клип из песни и фото», 23.12).

One vision-model request per photo describes what a director needs: clothing (a
uniform, insignia, civilian), approximate age, setting and mood. A police uniform
on the photo is part of the hero's role, so the treatment builds the song's world
around it. Never logged; cached per photo digest by the caller.
"""
from __future__ import annotations

import json
import re

PROMPT = (
    "You help a music-video director. Describe the person in this photo for casting, in English, short and "
    "concrete. Do not identify who the person is and do not guess a name. Return ONE JSON object only: "
    '{"clothing": "what they wear, incl. uniform type, rank insignia, colours", '
    '"role_hint": "the role or profession the clothing suggests, or \'civilian\'", '
    '"age": "approximate age range", "setting": "where the photo was taken", '
    '"mood": "expression and mood"}'
)


def _text(value, limit=200) -> str:
    return " ".join(str(value or "").split())[:limit]


def parse(raw: str) -> dict:
    match = re.search(r"\{.*\}", str(raw or ""), re.S)
    if not match:
        raise ValueError("no JSON object in photo description")
    data = json.loads(match.group(0))
    out = {k: _text(data.get(k)) for k in ("clothing", "role_hint", "age", "setting", "mood")}
    if not out["clothing"]:
        raise ValueError("photo description needs clothing")
    return out


def prompt_lines(hero: dict) -> str:
    """For the treatment / shot prompts."""
    if not hero:
        return "unknown (no photo description)"
    return (f"clothing: {hero.get('clothing') or '?'}; role suggested by clothing: {hero.get('role_hint') or '?'}; "
            f"age: {hero.get('age') or '?'}; photo setting: {hero.get('setting') or '?'}")
