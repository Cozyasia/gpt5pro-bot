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
    AVITO = "avito"


class Stage(str, Enum):
    OUTPUT = "output"
    MARKETPLACE = "marketplace"
    REFERENCES = "references"
    BRIEF = "brief"
    REVIEW = "review"
    SCRIPT_REVIEW = "script_review"
    SCRIPT_EDIT = "script_edit"
    SHOTLIST = "shotlist"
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
    video_script: str = ""
    video_script_confirmed: bool = False
    video_duration_seconds: int = 15
    generation_job_id: str = ""
    attributes_confirmed: bool = False
    approved: bool = False
    brief_answers: tuple[str, ...] = ()
    brief_step: int = 0
    shot_roles: tuple[str, ...] = ()


def compose_brief(
    answers: tuple[str, ...] | list[str],
    *,
    output: Output | str | None = None,
) -> str:
    """Keep seller-confirmed fields labeled for image prompts and infographic text."""
    labels = list(BRIEF_FIELD_LABELS)
    if output is not None and Output(output) == Output.PHOTOS:
        # This answer helps choose scenes; it is not a product feature to print.
        labels[2] = "Покупатель и сценарий"
    lines = []
    for label, answer in zip(labels, answers):
        value = str(answer or "").strip()
        if value:
            lines.append(f"{label}: {value}")
    return "\n".join(lines)


SHOT_ROLE_NAMES = {
    "angle": "Дополнительный ракурс",
    "detail": "Крупная деталь",
    "lifestyle": "Сцена использования",
    "packaging": "Товар и упаковка",
    "contents": "Комплектация",
}

SHOT_ROLE_INSTRUCTIONS = {
    "angle": "дополнительный естественный ракурс сбоку или сзади; сохраняй видимые детали и маркировку",
    "detail": "крупный план важной видимой детали и фактуры товара",
    "lifestyle": "товар в уместной реалистичной сцене использования; сохрани товар и упаковку без изменений",
    "packaging": "товар рядом с упаковкой, только если эта упаковка видна на исходных фотографиях",
    "contents": "фактическая комплектация из предметов, видимых на исходных фотографиях; не добавляй новые предметы",
}

_CATEGORY_SHOT_OPTIONS = {
    "beauty": ("detail", "lifestyle", "packaging", "angle", "contents"),
    "electronics": ("detail", "contents", "angle", "lifestyle", "packaging"),
    "clothing": ("lifestyle", "detail", "angle", "packaging", "contents"),
    "food": ("detail", "packaging", "lifestyle", "contents", "angle"),
    "home": ("lifestyle", "detail", "contents", "angle", "packaging"),
    "generic": ("angle", "detail", "lifestyle", "packaging", "contents"),
}

_CATEGORY_SHOT_DEFAULTS = {
    "beauty": {"photos": ("detail", "lifestyle"), "complete": ("detail", "packaging", "lifestyle")},
    "electronics": {"photos": ("detail", "contents"), "complete": ("detail", "contents", "angle")},
    "clothing": {"photos": ("lifestyle", "detail"), "complete": ("lifestyle", "detail", "angle")},
    "food": {"photos": ("detail", "packaging"), "complete": ("detail", "packaging", "lifestyle")},
    "home": {"photos": ("lifestyle", "detail"), "complete": ("lifestyle", "detail", "contents")},
    "generic": {"photos": ("angle", "detail"), "complete": ("angle", "detail", "lifestyle")},
}


def _product_category(project: ProductProject) -> str:
    title = (project.brief_answers[0] if project.brief_answers else "").lower()
    groups = (
        ("beauty", ("парфюм", "духи", "космет", "крем", "сыворот", "помад", "шампун", "бальзам", "маска для лица", "тушь", "дезодорант")),
        ("clothing", ("одежд", "футбол", "плать", "куртк", "обув", "кроссов", "сумк", "брюк", "рубаш", "джинс", "шапк", "костюм", "белье")),
        ("electronics", ("электрон", "телефон", "смартфон", "наушник", "планшет", "камера", "заряд", "гаджет", "мышь", "клавиатур", "колонк", "блендер", "чайник")),
        ("food", ("пищев", "продукт питания", "еда", "кофе", "чай", "шоколад", "напит", "масло", "сахар", "сыр", "печенье", "круп", "специ", "сок")),
        ("home", ("мебель", "посуда", "интерьер", "светильник", "кухон", "декор", "текстиль", "полотен", "ваза", "стол", "стул", "круж")),
    )
    for category, keywords in groups:
        if any(keyword in title for keyword in keywords):
            return category
    return "generic"


def shot_role_options(project: ProductProject) -> tuple[str, ...]:
    """Return a simple category-based shortlist; the seller can choose the shots."""
    return _CATEGORY_SHOT_OPTIONS[_product_category(project)]


def required_shot_roles(project: ProductProject) -> int:
    if project.output == Output.PHOTOS:
        return 2
    if project.output == Output.COMPLETE:
        return 3
    return 0


def default_shot_roles(project: ProductProject) -> tuple[str, ...]:
    count = required_shot_roles(project)
    if not count:
        return ()
    category = _product_category(project)
    package = "photos" if project.output == Output.PHOTOS else "complete"
    selected = _CATEGORY_SHOT_DEFAULTS[category][package]
    options = shot_role_options(project)
    roles = tuple(role for role in options if role in selected)
    if len(roles) < count:
        roles += tuple(role for role in options if role not in roles)[:count - len(roles)]
    return roles[:count]


def toggle_shot_role(project: ProductProject, role: str) -> ProductProject:
    if project.stage != Stage.SHOTLIST:
        raise ValueError("План кадров сейчас недоступен.")
    options = shot_role_options(project)
    if role not in options:
        raise ValueError("Этот кадр не подходит для выбранной категории товара.")
    selected = set(project.shot_roles)
    if role in selected:
        selected.remove(role)
    else:
        if len(selected) >= required_shot_roles(project):
            raise ValueError(f"Выберите ровно {required_shot_roles(project)} дополнительных кадра.")
        selected.add(role)
    return replace(project, shot_roles=tuple(item for item in options if item in selected), approved=False)


def confirm_shotlist(project: ProductProject) -> ProductProject:
    if project.stage != Stage.SHOTLIST or not project.attributes_confirmed:
        raise ValueError("Сначала подтвердите характеристики товара.")
    required = required_shot_roles(project)
    if len(project.shot_roles) != required:
        raise ValueError(f"Выберите ровно {required} дополнительных кадра, затем подтвердите план.")
    if len(set(project.shot_roles)) != len(project.shot_roles) or any(role not in shot_role_options(project) for role in project.shot_roles):
        raise ValueError("В плане есть неподдерживаемый тип кадра. Выберите кадры заново.")
    return replace(project, stage=Stage.APPROVAL, approved=False)


def select_output(project: ProductProject, output: Output) -> ProductProject:
    if project.stage != Stage.OUTPUT:
        raise ValueError("Output selection is not expected")
    selected = Output(output)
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
        video_script="",
        video_script_confirmed=False,
        generation_job_id="",
        attributes_confirmed=False,
        approved=False,
        shot_roles=(),
    )


def set_video_script_preview(project: ProductProject, text: str) -> ProductProject:
    if project.stage != Stage.APPROVAL or project.output != Output.VIDEO:
        raise ValueError("Video script preview is not expected")
    script = str(text or "").strip()
    if not script or len(script) > 1200:
        raise ValueError("Сценарий должен содержать от 1 до 1200 символов.")
    return replace(
        project, video_script=script, video_script_confirmed=False,
        stage=Stage.SCRIPT_REVIEW, generation_job_id="",
    )


def begin_video_script_edit(project: ProductProject) -> ProductProject:
    if project.stage != Stage.SCRIPT_REVIEW or project.output != Output.VIDEO:
        raise ValueError("Сценарий нельзя редактировать на этом шаге")
    return replace(project, stage=Stage.SCRIPT_EDIT, video_script_confirmed=False)


def edit_video_script(project: ProductProject, text: str) -> ProductProject:
    if project.stage != Stage.SCRIPT_EDIT or project.output != Output.VIDEO:
        raise ValueError("Сценарий нельзя редактировать на этом шаге")
    script = str(text or "").strip()
    if not script or len(script) > 1200:
        raise ValueError("Сценарий должен содержать от 1 до 1200 символов.")
    return replace(
        project, video_script=script, video_script_confirmed=False,
        stage=Stage.SCRIPT_REVIEW, generation_job_id="",
    )


def approve_video_script(project: ProductProject) -> ProductProject:
    if project.stage != Stage.SCRIPT_REVIEW or project.output != Output.VIDEO:
        raise ValueError("Нет сценария для подтверждения")
    if not project.video_script.strip():
        raise ValueError("Сначала подготовьте текст для ролика")
    return replace(
        project, stage=Stage.APPROVAL, video_script_confirmed=True,
        generation_job_id="",
    )


def set_generation_job_id(project: ProductProject, job_id: str) -> ProductProject:
    value = str(job_id or "").strip()
    if not value:
        raise ValueError("Не задан идентификатор задания")
    return replace(project, generation_job_id=value)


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
        brief=compose_brief(answers, output=project.output),
        brief_answers=tuple(answers),
        brief_step=next_step,
        stage=Stage.REVIEW if next_step == len(BRIEF_FIELD_LABELS) else Stage.BRIEF,
        video_script="",
        video_script_confirmed=False,
        generation_job_id="",
        attributes_confirmed=False,
        approved=False,
        shot_roles=(),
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
        brief=compose_brief(answers, output=project.output),
        brief_answers=tuple(answers),
        brief_step=next_step,
        stage=Stage.REVIEW if next_step == len(BRIEF_FIELD_LABELS) else Stage.BRIEF,
        video_script="",
        video_script_confirmed=False,
        generation_job_id="",
        attributes_confirmed=False,
        approved=False,
        shot_roles=(),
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
        brief=compose_brief(answers, output=project.output),
        brief_answers=tuple(answers),
        brief_step=step,
        video_script="",
        video_script_confirmed=False,
        generation_job_id="",
        attributes_confirmed=False,
        approved=False,
        shot_roles=(),
    )


def confirm_attributes(project: ProductProject) -> ProductProject:
    if project.stage != Stage.REVIEW:
        raise ValueError("Review is not expected")
    if project.output in (Output.PHOTOS, Output.COMPLETE):
        required = required_shot_roles(project)
        roles = tuple(project.shot_roles)
        if (
            len(roles) != required
            or len(set(roles)) != len(roles)
            or any(role not in shot_role_options(project) for role in roles)
        ):
            roles = default_shot_roles(project)
        return replace(
            project,
            attributes_confirmed=True,
            stage=Stage.SHOTLIST,
            shot_roles=roles,
            approved=False,
        )
    return replace(project, attributes_confirmed=True, stage=Stage.APPROVAL, shot_roles=())


def approve(project: ProductProject, *, quote_accepted: bool) -> ProductProject:
    if project.stage != Stage.APPROVAL or not project.attributes_confirmed:
        raise ValueError("Attributes have not been confirmed")
    if not quote_accepted:
        raise ValueError("Explicit cost acceptance required")
    return replace(project, approved=True)


def upload_message(project: ProductProject) -> str:
    count = len(project.reference_ids)
    next_step = (
        'Чтобы добавить ещё фото, нажмите на скрепку 📎 рядом с полем ввода, '
        'выберите изображение и отправьте его. Когда закончите, нажмите «Продолжить».'
        if count
        else 'Загрузите главное фото товара: нажмите на скрепку 📎 рядом с полем ввода, '
        'выберите изображение и отправьте его. Если фото несколько, начните с главного ракурса.'
    )
    return f'Загружено фотографий: {count}/30.\n{next_step}'
