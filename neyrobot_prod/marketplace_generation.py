"""Fail-closed product generation preparation; no provider calls or billing.

Keeps marketplace intake independent from paid image/video executors until
provider capability, cost, and consent have been explicitly verified.
"""
from __future__ import annotations

from dataclasses import dataclass

from .marketplace_studio import (
    Output, ProductProject, Stage, shot_role_options, required_shot_roles, default_shot_roles,
)


@dataclass(frozen=True)
class GenerationRequest:
    output: Output
    marketplace: str
    reference_file_ids: tuple[str, ...]
    brief: str
    shot_roles: tuple[str, ...] = ()


def prepare_generation(project: ProductProject) -> GenerationRequest:
    """Validate a complete project before downloading or generating media."""
    if project.stage != Stage.APPROVAL or not project.attributes_confirmed:
        raise ValueError("Сначала подтвердите характеристики товара.")
    if project.output is None or project.marketplace is None:
        raise ValueError("Выберите результат и маркетплейс.")
    if not project.reference_ids:
        raise ValueError("Загрузите фотографии товара.")
    if not project.brief.strip():
        raise ValueError("Добавьте описание товара.")
    roles = tuple(project.shot_roles)
    if project.output in (Output.PHOTOS, Output.COMPLETE):
        required = required_shot_roles(project)
        if not roles:
            roles = default_shot_roles(project)  # legacy saved drafts before the shot-list step
        if (
            len(roles) != required
            or len(set(roles)) != len(roles)
            or any(role not in shot_role_options(project) for role in roles)
        ):
            raise ValueError("Подтвердите план кадров перед расчётом стоимости.")
    elif roles:
        raise ValueError("Для выбранного формата не должен быть задан дополнительный план кадров.")
    return GenerationRequest(
        output=project.output,
        marketplace=project.marketplace.value,
        reference_file_ids=project.reference_ids,
        brief=project.brief,
        shot_roles=roles,
    )


def ensure_paid_generation_ready(*, provider_enabled: bool, quoted_credits: int | None,
                                 quote_accepted: bool) -> None:
    """Refuse paid execution until a provider and explicit price consent exist."""
    if not provider_enabled:
        raise RuntimeError("Генератор карточек товара пока не подключён.")
    if quoted_credits is None or quoted_credits <= 0:
        raise ValueError("Нет подтверждённой стоимости генерации.")
    if not quote_accepted:
        raise ValueError("Необходимо согласие на списание кредитов.")


MARKETPLACE_NAMES = {
    "wildberries": "Wildberries",
    "ozon": "Ozon",
    "yandex": "Яндекс Маркет",
    "amazon": "Amazon",
    "generic": "универсального каталога",
}


def build_product_image_prompt(
    request: GenerationRequest,
    *,
    shot_instruction: str | None = None,
) -> str:
    """Prepare a grounded image-editing brief for an image-to-image provider.

    Reference images are sent separately as image inputs; this prompt alone
    must never be treated as sufficient to recreate an exact product.
    """
    if request.output not in (Output.PHOTOS, Output.INFOGRAPHICS, Output.COMPLETE):
        raise ValueError("Для видео нужен отдельный видеоконвейер.")
    if not request.reference_file_ids:
        raise ValueError("Для точного изображения нужны фотографии товара.")
    destination = MARKETPLACE_NAMES.get(request.marketplace)
    if destination is None:
        raise ValueError("Неизвестный маркетплейс.")
    style = (
        "Подготовь основу инфографики без букв, цифр и подписей. Размести товар целиком в левой части кадра; "
        "правую треть оставь свободной от предметов и деталей, чтобы поверх неё отдельно наложить "
        "подтверждённые факты с точным текстом."
        if request.output == Output.INFOGRAPHICS
        else "Создай фотореалистичное студийное предметное фото с мягким светом, "
             "чистым фоном и реалистичными тенями. Не добавляй текст и подписи."
    )
    shot = (
        f" Коммерческий кадр: {shot_instruction.strip()}."
        if shot_instruction and shot_instruction.strip()
        else ""
    )
    return (
        f"Задача: рекламная карточка товара для {destination}. "
        "Используй приложенные изображения товара как обязательные визуальные референсы. "
        "Если фотографии переданы на одном листе, воспринимай каждую панель как отдельный снимок того же товара; "
        "не повторяй сетку, поля и раскладку листа в результате. "
        "Считай товар неизменяемым: сохрани форму, упаковку, видимую маркировку, "
        "логотипы, цвет, материал, фактуру, пропорции и количество предметов. "
        "Не придумывай характеристики и детали, которых нет в референсе. "
        "Не переписывай нечитаемые надписи и не добавляй невидимые элементы комплекта, "
        "сертификаты или маркировку. Не изменяй товар ради красоты. "
        "Убери руку и случайные предметы окружения, если инструкция конкретного кадра "
        "не просит сцену использования; посторонний фон замени на коммерческую постановку. "
        "Во всём наборе сохраняй единый свет, цветовую палитру, масштаб товара "
        "и характер фона; меняй только ракурс или сцену из инструкции конкретного кадра. "
        "Главное изображение должно ясно показывать товар без ценников, логотипов площадки "
        "и рекламных надписей. Учитывай пожелания к фону из брифа, "
        "но ограничения сохранности товара имеют приоритет. "
        f"{style}{shot} "
        "Бриф продавца: "
        + request.brief
    )
