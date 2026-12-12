"""Navigation routes aligned with handlers verified in the current application.

This is a presentation-only mapping, not an authorization or handler registry.
The Mini App only receives stable, allow-listed slugs. ``SECTIONS`` holds the
top-level Studio menu; ``WORK_ACTIONS`` holds direct handoffs from its Work hub.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class StudioSection:
    slug: str
    title: str
    callback: str | None
    verified_source: str


SECTIONS = (
    StudioSection("market", "Маркетплейсы", "ent:brief:product_ad", "current main: ent:brief:product_ad callback"),
    StudioSection("medicine", "AI-Медицина", "mode:medicine", "current main: on_mode_cb"),
    StudioSection("video", "AI-Видео", "act:fun:textvideo", "current main: on_mode_cb"),
    StudioSection("realty", "Недвижимость", "revideo:start", "current main commit #221"),
    StudioSection("celebrity", "Селфи со звездой", "fun:aiselfie", "current main: AI-selfie high-priority handler"),
    StudioSection("photo", "AI-Фотостудия", "ent:menu:photo", "current main: photo/effects menu"),
    StudioSection("music", "Музыка", "fun:music", "current main: on_cb_fun"),
    StudioSection("study", "Учёба", "mode:study", "current main: on_mode_cb"),
    StudioSection("work", "Работа", "mode:work", "current main: on_mode_cb"),
    StudioSection("assistant", "AI-Ассистент", "mode:root", "current main: on_mode_cb"),
    StudioSection("advert", "Реклама товара", "ent:brief:ugc_ad", "current main: UGC advertising brief"),
)

WORK_ACTIONS = (
    StudioSection("work_doc", "Письмо / документ", "act:work:doc", "current main: work document callback"),
    StudioSection("work_report", "Аналитика и файлы", "act:work:report", "current main: work report callback"),
    StudioSection("work_plan", "План / ToDo", "act:work:plan", "current main: work plan callback"),
    StudioSection("work_checklist", "Чек-лист / инструкция", "act:work:plan", "current main: work plan callback"),
    StudioSection("work_idea", "Идеи / бриф", "act:work:idea", "current main: work ideas callback"),
    StudioSection("work_presentation", "Презентация PDF + PPTX", "act:work:presentation", "current main: presentation studio callback"),
    StudioSection("work_catalog", "Каталог PDF + PPTX", "act:work:catalog_pdf", "current main: catalog studio callback"),
    StudioSection("work_logo", "Создать логотип", "act:work:logo", "current main: business logo callback"),
    StudioSection("work_retouch", "Удалить водяной знак", "act:work:watermark", "current main: image retouch callback"),
    StudioSection("work_voice", "Речь ↔ текст", "act:open:voice", "current main: voice tools callback"),
)


def verified_callback(slug: str) -> str | None:
    section = verified_section(slug)
    return section.callback if section is not None else None


def verified_section(slug: str) -> StudioSection | None:
    """Return catalog metadata only when the section has a verified callback."""
    return next(
        (section for section in (*SECTIONS, *WORK_ACTIONS) if section.slug == slug and section.callback),
        None,
    )
