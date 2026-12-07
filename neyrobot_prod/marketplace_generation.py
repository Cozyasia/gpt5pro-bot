"""Fail-closed product generation preparation; no provider calls or billing.

Keeps marketplace intake independent from paid image/video executors until
provider capability, cost, and consent have been explicitly verified.
"""
from __future__ import annotations

from dataclasses import dataclass

from .marketplace_studio import (
    Output, ProductProject, Stage, shot_role_options, required_shot_roles, default_shot_roles,
)
from .marketplace_profiles import marketplace_profile


@dataclass(frozen=True)
class GenerationRequest:
    output: Output
    marketplace: str
    reference_file_ids: tuple[str, ...]
    brief: str
    video_script: str = ""
    video_duration_seconds: int = 15
    aspect_ratio: str = "9:16"
    shot_roles: tuple[str, ...] = ()


def prepare_generation(
    project: ProductProject, *, require_video_script: bool = True
) -> GenerationRequest:
    """Validate a complete project before downloading or generating media."""
    if project.stage != Stage.APPROVAL or not project.attributes_confirmed:
        raise ValueError("Сначала подтвердите характеристики товара.")
    if project.output is None or project.marketplace is None:
        raise ValueError("Выберите результат и маркетплейс.")
    if not project.reference_ids:
        raise ValueError("Загрузите фотографии товара.")
    if not project.brief.strip():
        raise ValueError("Добавьте описание товара.")
    if project.output == Output.VIDEO:
        if require_video_script and not project.video_script_confirmed:
            raise ValueError("Сначала проверьте и подтвердите текст ролика.")
        if not 4 <= int(project.video_duration_seconds or 0) <= 30:
            raise ValueError("Длительность видео должна быть от 4 до 30 секунд.")
        if require_video_script and not project.video_script.strip():
            raise ValueError("Сначала подготовьте текст ролика.")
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
        video_script=project.video_script,
        video_duration_seconds=int(project.video_duration_seconds or 15),
        aspect_ratio="9:16",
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
    "avito": "Avito",
    "generic": "Универсальная площадка",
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
    profile = marketplace_profile(request.marketplace)
    destination = MARKETPLACE_NAMES.get(request.marketplace, profile.name)
    is_main_shot = not shot_instruction or "главное изображение" in shot_instruction.casefold()
    needs_infographic_space = (
        request.output in (Output.INFOGRAPHICS, Output.COMPLETE) and is_main_shot
    )
    if needs_infographic_space:
        visual_goal = (
            "Это первый, чистый кадр комплекта и одновременно основа отдельной инфографики. "
            "Покажи товар целиком и достаточно крупно в левой части кадра; справа оставь около 38% "
            "спокойного свободного фона. Эту область позже точно заполнит отдельный рендерер. "
            "Не рисуй там текст, рамки, плашки, значки или декоративные линии."
        )
    else:
        visual_goal = (
            "Это чистое студийное фото для галереи: товар целиком, крупно и в фокусе; "
            "не оставляй искусственно пустую половину кадра."
        )
    shot = (
        f" Конкретный кадр: {shot_instruction.strip()}."
        if shot_instruction and shot_instruction.strip()
        else ""
    )
    return (
        f"Задача: создать товарное изображение для площадки {destination}. "
        f"Композиция: {profile.ratio_prompt}. "
        f"{profile.main_rules} "
        "Используй приложенные фотографии как обязательные референсы одного и того же товара. "
        "Если фотографии переданы на одном листе, воспринимай панели как разные снимки; "
        "не повторяй сетку, поля или раскладку листа. "
        "Сохрани без изменений форму, упаковку, видимую маркировку, логотипы самого товара, "
        "цвет, материал, фактуру, пропорции и количество предметов. "
        "Не придумывай характеристики, детали, комплектацию, сертификаты и надписи; "
        "не переписывай нечитаемый текст и не меняй товар ради красоты. "
        "Не добавляй текст, цифры, цену, скидку, контакты, логотип маркетплейса, "
        "водяной знак или рекламный призыв. "
        "Убирай случайное окружение только если это не скрывает реальное состояние товара; "
        "фон и сцену выбирай по пожеланиям пользователя. "
        "Ограничения площадки и сохранение самого товара важнее декоративного стиля. "
        + (
            profile.infographic_rules
            if request.output in (Output.INFOGRAPHICS, Output.COMPLETE)
            else "Для этого формата нужны только чистые фотографии без инфографики."
        ) + " "
        + visual_goal + shot + " "
        "Во всём наборе сохраняй одинаковые цвет товара, масштаб, характер освещения "
        "и общую палитру; меняй только указанный ракурс или сцену. "
        "Бриф продавца: "

        + request.brief
    )


def build_product_video_prompt(request: GenerationRequest) -> str:
    """Build a reference-grounded vertical ad with a Russian-speaking presenter."""
    if request.output != Output.VIDEO:
        raise ValueError("Выбран не видеоформат")
    if not request.reference_file_ids:
        raise ValueError("Для ролика нужна фотография товара")
    if not request.video_script.strip():
        raise ValueError("Для ролика нужен подтверждённый текст")
    if request.aspect_ratio != "9:16":
        raise ValueError("Для первого формата доступно только вертикальное видео 9:16")
    return (
        f"Создай вертикальный рекламный видеоролик 9:16 длительностью "
        f"ровно {request.video_duration_seconds} секунд. Один естественный, "
        "доброжелательный AI-ведущий смотрит в камеру, говорит по-русски с "
        "естественной синхронизацией губ и показывает товар из приложенного "
        "референса. В ролике должны быть реальные движения ведущего и камеры: "
        "демонстрация товара, смена крупности или ракурса; не ограничивайся "
        "наездом на неподвижную фотографию. Сохрани форму, цвет, рисунок, "
        "упаковку, логотип и видимые детали товара по референсу. Не добавляй "
        "неподтверждённые характеристики, аксессуары, скидки или обещания. "
        "Не генерируй надписи, субтитры, цены, водяные знаки и интерфейсы; "
        "надписи модели могут быть искажены. Диктор произносит ровно этот текст, "
        "без повторов и дополнительной фразы:\n"
        f"{request.video_script.strip()}\n\n"
        "Подтверждённые сведения о товаре:\n"
        f"{request.brief.strip()}"
    )
