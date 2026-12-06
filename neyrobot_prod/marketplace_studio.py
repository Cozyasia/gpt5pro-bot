"""Pure state transitions for marketplace product-card intake.

No Telegram, provider, network, or credit side effects. The adapter must persist
session snapshots and call these functions before generating anything.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum


class Output(str, Enum):
    PHOTOS = "photos"
    INFOGRAPHICS = "infographics"
    VIDEO = "video"
    COMPLETE = "complete"


class Marketplace(str, Enum):
    WILDBERRIES = "wildberries"
    OZON = "ozon"
    YANDEX = "yandex"
    AMAZON = "amazon"
    GENERIC = "generic"


class Stage(str, Enum):
    OUTPUT = "output"
    MARKETPLACE = "marketplace"
    REFERENCES = "references"
    BRIEF = "brief"
    REVIEW = "review"
    APPROVAL = "approval"


BRIEF_FIELD_LABELS = (
    "Товар",
    "Точные характеристики",
    "Дополнительные сведения",
    "Визуальный стиль и ограничения",
)


@dataclass(frozen=True)
class ProductProject:
    output: Output | None = None
    marketplace: Marketplace | None = None
    stage: Stage = Stage.OUTPUT
    reference_ids: tuple[str, ...] = ()
    brief: str = ""
    attributes_confirmed: bool = False
    approved: bool = False
    brief_answers: tuple[str, ...] = ()
    brief_step: int = 0


def compose_brief(answers: tuple[str, ...] | list[str]) -> str:
    """Keep seller-confirmed fields labeled for image prompts and infographic text."""
    lines = []
    for label, answer in zip(BRIEF_FIELD_LABELS, answers):
        value = str(answer or "").strip()
        if value:
            lines.append(f"{label}: {value}")
    return "\n".join(lines)


def select_output(project: ProductProject, output: Output) -> ProductProject:
    if project.stage != Stage.OUTPUT:
        raise ValueError("Output selection is not expected")
    selected = Output(output)
    if selected == Output.VIDEO:
        raise ValueError("Видео товара пока не подключено. Выберите комплект фотографий.")
    return replace(project, output=selected, stage=Stage.MARKETPLACE)


def select_marketplace(project: ProductProject, marketplace: Marketplace) -> ProductProject:
    if project.stage != Stage.MARKETPLACE:
        raise ValueError("Marketplace selection is not expected")
    return replace(project, marketplace=Marketplace(marketplace), stage=Stage.REFERENCES)


def add_references(project: ProductProject, reference_ids: tuple[str, ...]) -> ProductProject:
    if project.stage != Stage.REFERENCES:
        raise ValueError("Reference upload is not expected")
    unique = tuple(dict.fromkeys((*project.reference_ids, *(str(x) for x in reference_ids if x))))
    if len(unique) > 30:
        raise ValueError("Maximum 30 references per project")
    return replace(project, reference_ids=unique)


def continue_after_references(project: ProductProject) -> ProductProject:
    if project.stage != Stage.REFERENCES:
        raise ValueError("Continue is not expected")
    if not project.reference_ids:
        raise ValueError("Загрузите хотя бы одну фотографию товара")
    return replace(project, stage=Stage.BRIEF)


def set_brief(project: ProductProject, text: str) -> ProductProject:
    """Compatibility path for existing projects with one previously collected brief."""
    if project.stage != Stage.BRIEF:
        raise ValueError("Brief is not expected")
    if not text.strip():
        raise ValueError("Brief cannot be empty")
    return replace(
        project,
        brief=text.strip(),
        brief_answers=(),
        brief_step=0,
        stage=Stage.REVIEW,
        attributes_confirmed=False,
        approved=False,
    )


def set_brief_answer(project: ProductProject, text: str) -> ProductProject:
    """Save one answer in the four-step seller brief."""
    if project.stage != Stage.BRIEF:
        raise ValueError("Brief is not expected")
    step = project.brief_step
    if not 0 <= step < len(BRIEF_FIELD_LABELS):
        raise ValueError("Brief step is not expected")
    answer = str(text or "").strip()
    if not answer:
        if step == 0:
            raise ValueError("Укажите название или категорию товара.")
        raise ValueError("Напишите ответ или нажмите «Пропустить вопрос».")
    answers = list(project.brief_answers[:len(BRIEF_FIELD_LABELS)])
    answers.extend([""] * (len(BRIEF_FIELD_LABELS) - len(answers)))
    answers[step] = answer
    next_step = step + 1
    return replace(
        project,
        brief=compose_brief(answers),
        brief_answers=tuple(answers),
        brief_step=next_step,
        stage=Stage.REVIEW if next_step == len(BRIEF_FIELD_LABELS) else Stage.BRIEF,
        attributes_confirmed=False,
        approved=False,
    )


def skip_brief_answer(project: ProductProject) -> ProductProject:
    """Skip an optional fact/style question without inventing product claims."""
    if project.stage != Stage.BRIEF:
        raise ValueError("Brief is not expected")
    step = project.brief_step
    if not 1 <= step < len(BRIEF_FIELD_LABELS):
        raise ValueError("Первый вопрос о товаре пропустить нельзя.")
    answers = list(project.brief_answers[:len(BRIEF_FIELD_LABELS)])
    answers.extend([""] * (len(BRIEF_FIELD_LABELS) - len(answers)))
    answers[step] = ""
    next_step = step + 1
    return replace(
        project,
        brief=compose_brief(answers),
        brief_answers=tuple(answers),
        brief_step=next_step,
        stage=Stage.REVIEW if next_step == len(BRIEF_FIELD_LABELS) else Stage.BRIEF,
        attributes_confirmed=False,
        approved=False,
    )


def previous_brief_answer(project: ProductProject) -> ProductProject:
    """Return to the previous prompt and clear its answer so it can be corrected."""
    if project.stage != Stage.BRIEF or project.brief_step <= 0:
        raise ValueError("Previous brief question is not available")
    step = project.brief_step - 1
    answers = list(project.brief_answers[:len(BRIEF_FIELD_LABELS)])
    answers.extend([""] * (len(BRIEF_FIELD_LABELS) - len(answers)))
    answers[step:] = [""] * (len(BRIEF_FIELD_LABELS) - step)
    return replace(
        project,
        brief=compose_brief(answers),
        brief_answers=tuple(answers),
        brief_step=step,
        attributes_confirmed=False,
        approved=False,
    )


def confirm_attributes(project: ProductProject) -> ProductProject:
    if project.stage != Stage.REVIEW:
        raise ValueError("Review is not expected")
    return replace(project, attributes_confirmed=True, stage=Stage.APPROVAL)


def approve(project: ProductProject, *, quote_accepted: bool) -> ProductProject:
    if project.stage != Stage.APPROVAL or not project.attributes_confirmed:
        raise ValueError("Attributes have not been confirmed")
    if not quote_accepted:
        raise ValueError("Explicit cost acceptance required")
    return replace(project, approved=True)


def upload_message(project: ProductProject) -> str:
    count = len(project.reference_ids)
    return f"Загружено фотографий: {count}/30. Добавить ещё или продолжить?"
