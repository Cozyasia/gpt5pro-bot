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
    SCRIPT_REVIEW = "script_review"
    SCRIPT_EDIT = "script_edit"
    APPROVAL = "approval"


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


def select_output(project: ProductProject, output: Output) -> ProductProject:
    if project.stage != Stage.OUTPUT:
        raise ValueError("Output selection is not expected")
    return replace(project, output=Output(output), stage=Stage.MARKETPLACE)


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
    if project.stage != Stage.BRIEF:
        raise ValueError("Brief is not expected")
    if not text.strip():
        raise ValueError("Brief cannot be empty")
    return replace(
        project, brief=text.strip(), stage=Stage.REVIEW, video_script="",
        video_script_confirmed=False, generation_job_id="",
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
