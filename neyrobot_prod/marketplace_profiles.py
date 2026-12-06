"""Marketplace-specific image composition and listing conventions.

These profiles guide generated creative; they are not a substitute for each
marketplace's live category-specific moderation rules.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MarketplaceProfile:
    value: str
    name: str
    canvas_size: tuple[int, int] | None
    provider_size: str
    ratio_label: str
    ratio_prompt: str
    main_rules: str
    infographic_rules: str
    summary: str
    accent: tuple[int, int, int, int]


_PROFILES = {
    "wildberries": MarketplaceProfile(
        value="wildberries",
        name="Wildberries",
        canvas_size=(1200, 1600),
        provider_size="1200x1600",
        ratio_label="вертикальный формат 3:4",
        ratio_prompt="вертикальная композиция 3:4; итоговый файл будет приведён к 1200×1600 без обрезания товара",
        main_rules=(
            "Для обложки: покажи товар целиком, крупно, резко и без текста, рамок, плашек, цен, "
            "логотипов площадки и водяных знаков. Избегай кислотных цветов и кричащих декоративных элементов."
        ),
        infographic_rules=(
            "Для дополнительной инфографики: только до трёх коротких подтверждённых фактов; "
            "крупный контрастный шрифт, свободные поля, товар не перекрывать."
        ),
        summary="обложка без надписей; факты — отдельной инфографикой, без перегруженных плашек",
        accent=(207, 54, 126, 255),
    ),
    "ozon": MarketplaceProfile(
        value="ozon",
        name="Ozon",
        canvas_size=(1200, 1600),
        provider_size="1200x1600",
        ratio_label="вертикальный формат 3:4",
        ratio_prompt="вертикальная композиция 3:4; итоговый файл будет приведён к 1200×1600 без обрезания товара",
        main_rules=(
            "Для основного фото: товар целиком, чётко и крупно; обложка без рекламных надписей, "
            "цен, скидок, контактных данных, призывов к действию, логотипа площадки и водяных знаков."
        ),
        infographic_rules=(
            "Для дополнительной инфографики: не более трёх кратких подтверждённых характеристик; "
            "без цен, скидок, контактов, призывов к действию, логотипов и обещаний, которых нет в брифе."
        ),
        summary="обложка без промо-текста; инфографика без цены, скидок, контактов и призывов к действию",
        accent=(115, 59, 198, 255),
    ),
    "yandex": MarketplaceProfile(
        value="yandex",
        name="Яндекс Маркет",
        canvas_size=(1200, 1600),
        provider_size="1200x1600",
        ratio_label="вертикальный формат 3:4",
        ratio_prompt="вертикальная композиция 3:4; итоговый файл будет приведён к 1200×1600 без обрезания товара",
        main_rules=(
            "Для главного фото: нейтральный светлый фон, товар целиком и занимает большую часть кадра; "
            "не добавляй рекламные надписи, цены, скидки, логотипы магазина или площадки и водяные знаки."
        ),
        infographic_rules=(
            "Для дополнительной инфографики: до трёх коротких фактов из подтверждённых данных; "
            "не добавляй рекламные обещания, цену, скидку, контакты, логотипы и призывы к действию."
        ),
        summary="нейтральное чистое главное фото; инфографика только с подтверждёнными фактами",
        accent=(195, 141, 15, 255),
    ),
    "avito": MarketplaceProfile(
        value="avito",
        name="Avito",
        canvas_size=(1200, 1600),
        provider_size="1200x1600",
        ratio_label="вертикальный формат 3:4",
        ratio_prompt="вертикальная композиция 3:4; итоговый файл будет приведён к 1200×1600 без обрезания товара",
        main_rules=(
            "Для первого фото важна достоверность реального товара и его состояния: сохрани видимые следы, "
            "комплектацию, маркировку и упаковку; не создавай рекламный плакат, рамку или выдуманную сцену."
        ),
        infographic_rules=(
            "Если нужна инфографика, вынеси её на отдельное дополнительное изображение; "
            "покажи только подтверждённые характеристики и не скрывай состояние товара."
        ),
        summary="достоверное фото и состояние товара; без плакатной рекламы и выдуманных деталей",
        accent=(79, 111, 106, 255),
    ),
    "amazon": MarketplaceProfile(
        value="amazon",
        name="Amazon",
        canvas_size=(1200, 1200),
        provider_size="1200x1200",
        ratio_label="квадратный формат 1:1",
        ratio_prompt="квадратная композиция 1:1; итоговый файл будет приведён к 1200×1200 без обрезания товара",
        main_rules=(
            "Для главного изображения: товар крупно и целиком на чистом белом или очень светлом фоне; "
            "не добавляй текст, графику, рамки, цену, логотип площадки или водяной знак."
        ),
        infographic_rules=(
            "Дополнительная инфографика должна оставаться отдельным слайдом с краткими подтверждёнными фактами; "
            "главное фото при этом остаётся чистым."
        ),
        summary="чистое главное фото на светлом фоне; графика только на дополнительных слайдах",
        accent=(49, 68, 87, 255),
    ),
    "generic": MarketplaceProfile(
        value="generic",
        name="Универсальная площадка",
        canvas_size=(1200, 1600),
        provider_size="1200x1600",
        ratio_label="вертикальный формат 3:4",
        ratio_prompt="вертикальная композиция 3:4; итоговый файл будет приведён к 1200×1600 без обрезания товара",
        main_rules=(
            "Для главного фото: покажи товар целиком, крупно, без надписей, рамок, цен, логотипов и водяных знаков."
        ),
        infographic_rules=(
            "На отдельной инфографике используй не более трёх коротких фактов, подтверждённых продавцом; "
            "не добавляй цену, контакты, логотипы или неподтверждённые обещания."
        ),
        summary="чистое главное фото; краткая фактическая инфографика отдельным слайдом",
        accent=(79, 111, 106, 255),
    ),
}


def marketplace_profile(value: str | None) -> MarketplaceProfile:
    """Resolve common labels and aliases to a stable visual profile."""
    key = str(value or "generic").strip().casefold()
    compact = key.replace(" ", "").replace("-", "").replace("_", "")
    aliases = {
        "wb": "wildberries",
        "wildberries": "wildberries",
        "ozon": "ozon",
        "yandex": "yandex",
        "яндекс": "yandex",
        "яндексмаркет": "yandex",
        "avito": "avito",
        "авито": "avito",
        "amazon": "amazon",
        "generic": "generic",
        "универсальный": "generic",
    }
    return _PROFILES.get(aliases.get(compact, compact), _PROFILES["generic"])
