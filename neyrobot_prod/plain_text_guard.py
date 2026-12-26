# -*- coding: utf-8 -*-
"""Strip Markdown that Telegram would show literally.

Model answers are sent from many places without parse_mode, so ``**bold**``,
``__bold__`` and ``# headings`` appear as raw characters.  This guard wraps
ExtBot.send_message / edit_message_text once and cleans only messages sent
WITHOUT parse_mode or entities.  URLs are kept byte for byte; messages with
code blocks are left untouched (``**`` may be an exponent there).
"""
from __future__ import annotations

import functools
import re

_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")
_BOLD_RE = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", re.S)
_UNDER_RE = re.compile(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)", re.S)
_HEADING_RE = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+", re.M)
_FLAG = "_neyronix_plain_text_guard"


def clean(text):
    if not isinstance(text, str) or "```" in text:
        return text
    if "**" not in text and "__" not in text and "#" not in text:
        return text
    urls: list[str] = []

    def keep(match: re.Match) -> str:
        urls.append(match.group(0))
        return f"\x00{len(urls) - 1}\x00"

    out = _URL_RE.sub(keep, text)
    out = _BOLD_RE.sub(r"\1", out)
    out = _UNDER_RE.sub(r"\1", out)
    out = _HEADING_RE.sub("", out)
    return re.sub(r"\x00(\d+)\x00", lambda m: urls[int(m.group(1))], out)


def _no_markup(parse_mode, entities) -> bool:
    if entities:
        return False
    try:
        from telegram._utils.defaultvalue import DefaultValue
        parse_mode = DefaultValue.get_value(parse_mode)
    except Exception:
        pass
    return parse_mode is None


def _wrap(method, text_index: int, parse_mode_index: int):
    @functools.wraps(method)
    async def wrapper(self, *args, **kwargs):
        # parse_mode/entities passed positionally -> leave the call alone.
        if _no_markup(kwargs.get("parse_mode"), kwargs.get("entities")) and len(args) <= parse_mode_index:
            if "text" in kwargs:
                kwargs["text"] = clean(kwargs["text"])
            elif len(args) > text_index:
                args = list(args)
                args[text_index] = clean(args[text_index])
        return await method(self, *args, **kwargs)

    setattr(wrapper, _FLAG, True)
    return wrapper


def install() -> bool:
    from telegram.ext import ExtBot

    for name, text_index, parse_mode_index in (("send_message", 1, 2), ("edit_message_text", 0, 4)):
        method = getattr(ExtBot, name)
        if not getattr(method, _FLAG, False):
            setattr(ExtBot, name, _wrap(method, text_index, parse_mode_index))
    return True
