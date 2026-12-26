# -*- coding: utf-8 -*-
"""Document summary (study mode): structured prompt, plain-text cleanup and
Telegram-sized parts.  Pure helpers; main.py keeps the model call."""
from __future__ import annotations

import re

TELEGRAM_PART = 3800

_FORMAT = (
    "Пиши обычным текстом для Telegram: без Markdown, без звёздочек, решёток и обратных кавычек. "
    "Заголовки разделов — с эмодзи в начале строки, пункты — с «• ». "
    "Используй только факты из документа, ничего не придумывай. Русский язык."
)

_STRUCTURE = (
    "Сделай конспект документа по шаблону:\n"
    "📄 Документ: что это за документ (тип, тема, автор/организация, дата и объём, если указаны).\n"
    "💡 Суть: одна-две фразы о главном.\n"
    "🔢 Ключевые цифры и факты: числа, даты, количества, размеры по содержанию документа — каждое с тем, "
    "к чему оно относится. Сведения о самом файле (дата, объём) сюда не повторяй.\n"
    "🗂 Содержание по разделам: если в документе есть участки, этапы, главы или части — сгруппируй "
    "по ним и под каждым перечисли, что к нему относится (например «Участок 1: школа, детский сад, …»). "
    "Если один объект назван в разных местах по-разному, объедини его и укажи оба названия.\n"
    "❓ Чего в документе нет: не больше 5 пунктов — только то, что важно именно для документа такого "
    "типа (для рекламы — цены, сроки, адрес; для учебника — примеры, источники и т. п.).\n"
    "✅ Вопросы для самопроверки: 3 коротких вопроса по содержанию.\n"
    "Каждый факт упоминай один раз — не повторяй его в разных разделах."
)


def chunk_prompt(text: str, goal: str | None = None, meta: str = "") -> str:
    head = "Выпиши из фрагмента документа все факты, цифры, даты, названия и структуру (что к чему относится). "
    if goal:
        head += f"Цель пользователя: {goal}. "
    if meta:
        head += f"Сведения о файле: {meta}. "
    return head + _FORMAT + "\n\nФрагмент:\n" + text


def final_prompt(material: str, goal: str | None = None, meta: str = "", *, from_parts: bool) -> str:
    lead = _STRUCTURE
    if goal:
        lead += f"\nУчти цель пользователя: {goal} (длина, язык, акцент)."
    if meta:
        lead += f"\nСведения о файле: {meta}."
    source = "Тезисы по фрагментам документа" if from_parts else "Текст документа"
    return lead + "\n" + _FORMAT + f"\n\n{source}:\n" + material


_MD_PATTERNS = (
    (re.compile(r"\*\*(.+?)\*\*", re.S), r"\1"),
    (re.compile(r"__(.+?)__", re.S), r"\1"),
    (re.compile(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])"), r"\1"),
    (re.compile(r"`{1,3}([^`]*)`{1,3}"), r"\1"),
    (re.compile(r"^\s{0,3}#{1,6}\s*", re.M), ""),
    (re.compile(r"^(\s*)[-*]\s+", re.M), r"\1• "),
)


_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")


def to_plain(text: str) -> str:
    """Drop Markdown that Telegram would show literally (no parse_mode).
    URLs are kept byte for byte."""
    urls: list[str] = []

    def keep(match: re.Match) -> str:
        urls.append(match.group(0))
        return f"\x00{len(urls) - 1}\x00"

    out = _URL_RE.sub(keep, (text or "").strip())
    for pattern, repl in _MD_PATTERNS:
        out = pattern.sub(repl, out)
    out = re.sub(r"\x00(\d+)\x00", lambda m: urls[int(m.group(1))], out)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def split_parts(text: str, limit: int = TELEGRAM_PART) -> list[str]:
    """Split on paragraph/line boundaries so no message exceeds Telegram's limit."""
    text = (text or "").strip()
    if not text:
        return []
    parts: list[str] = []
    current = ""
    for line in text.split("\n"):
        while len(line) > limit:
            if current:
                parts.append(current.rstrip())
                current = ""
            parts.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            parts.append(current.rstrip())
            current = line
        else:
            current = candidate
    if current.strip():
        parts.append(current.rstrip())
    return parts


def file_meta(filename: str, kind: str, data: bytes | None = None) -> str:
    bits = [f"{kind}", f"«{filename}»"] if filename else [kind]
    if kind == "PDF" and data:
        try:
            from PyPDF2 import PdfReader
            from io import BytesIO
            bits.append(f"{len(PdfReader(BytesIO(data)).pages)} стр.")
        except Exception:
            pass
    return ", ".join(bits)
