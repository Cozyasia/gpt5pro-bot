from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TelegramScenario:
    """A task recipe from the Telegram bot, kept separate from model definitions."""

    id: str
    name: str
    category: str
    description: str
    steps: tuple[str, ...]
    model_ids: tuple[str, ...]
    tags: tuple[str, ...]
    icon: str
    warning: str | None = None

    def public(self, bot_username: str = "neyronixbot") -> dict[str, object]:
        username = (bot_username or "neyronixbot").strip().lstrip("@").split("/", 1)[0]
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "description": self.description,
            "steps": list(self.steps),
            "model_ids": list(self.model_ids),
            "tags": list(self.tags),
            "icon": self.icon,
            "warning": self.warning,
            "launch_url": f"https://t.me/{username}",
            "channel": "telegram",
        }


# These are workflows, not neural networks. Keeping them in their own registry
# prevents a bot recipe such as “video translation” from being mistaken for a
# provider/model card in the Web model hub.
TELEGRAM_SCENARIOS: tuple[TelegramScenario, ...] = (
    TelegramScenario(
        id="telegram-chat-documents",
        name="Чат и документы",
        category="work",
        description="Разбор PDF, DOCX, таблиц, скриншотов, перевод и подготовка материалов.",
        steps=("Отправьте задачу или файл", "Выберите режим обработки", "Получите ответ и сохраните его в истории"),
        model_ids=("gpt-chat", "speech-studio"),
        tags=("PDF", "DOCX", "анализ", "перевод"),
        icon="💬",
    ),
    TelegramScenario(
        id="telegram-photo-studio",
        name="Фото-мастерская",
        category="creative",
        description="Генерация, ретушь, замена фона, дорисовка и подготовка визуалов.",
        steps=("Загрузите изображение или опишите идею", "Выберите стиль и формат", "Получите готовый визуал"),
        model_ids=("openai-images", "midjourney-workflow"),
        tags=("фото", "ретушь", "фон", "визуал"),
        icon="🎨",
    ),
    TelegramScenario(
        id="telegram-photo-animation",
        name="Оживить фото",
        category="video",
        description="Превращение фотографии в короткий ролик с выбором подходящего видео-движка.",
        steps=("Загрузите фото", "Опишите движение и формат", "Выберите Runway, Kling или Sora 2"),
        model_ids=("runway-image-video", "kling-video", "sora-2-video"),
        tags=("image→video", "оживление", "Reels"),
        icon="🎞️",
        warning="Для фотографий с людьми основной безопасный маршрут — Runway или Kling; ограничения Sora зависят от входного материала.",
    ),
    TelegramScenario(
        id="telegram-short-video",
        name="Reels / Shorts",
        category="video",
        description="Сценарий, раскадровка и короткий ролик по тексту, фото или голосовому описанию.",
        steps=("Назовите тему, стиль и длительность", "Уточните формат 9:16 или 16:9", "Получите сцены и финальный ролик"),
        model_ids=("kling-video", "sora-2-video", "runway-image-video"),
        tags=("ролик", "сценарий", "9:16"),
        icon="▶️",
    ),
    TelegramScenario(
        id="telegram-video-translation-lipsync",
        name="Перевод видео и Lip Sync",
        category="video",
        description="Перевод речи, озвучка и синхронизация губ для подготовленного видео.",
        steps=("Загрузите исходный ролик", "Выберите язык и голос", "Получите переведённую версию"),
        model_ids=("speech-studio", "heygen-video"),
        tags=("перевод", "озвучка", "lip sync"),
        icon="🗣️",
        warning="Качество синхронизации зависит от исходного звука, лица и длительности ролика.",
    ),
    TelegramScenario(
        id="telegram-product-ad",
        name="Реклама товара",
        category="business",
        description="Бриф, карточки товара, UGC-сценарий и рекламный ролик на основе референсов.",
        steps=("Загрузите фото товара", "Опишите аудиторию и задачу", "Получите сценарий, визуалы и проморолик"),
        model_ids=("gpt-chat", "openai-images", "kling-video"),
        tags=("UGC", "маркетплейс", "реклама"),
        icon="📣",
    ),
    TelegramScenario(
        id="telegram-real-estate-video",
        name="Видеообзор недвижимости",
        category="business",
        description="Сборка сценария и короткого видеообзора объекта из фотографий и описания.",
        steps=("Добавьте фото объекта", "Передайте характеристики и локацию", "Получите текст, озвучку и монтажный план"),
        model_ids=("gpt-chat", "speech-studio", "kling-video"),
        tags=("недвижимость", "обзор", "озвучка"),
        icon="🏠",
    ),
    TelegramScenario(
        id="telegram-music-video",
        name="Музыка и вокальный клип",
        category="creative",
        description="Идея, текст, музыка, вокальная дорожка и визуальный клип в одном сценарии.",
        steps=("Опишите жанр и настроение", "Подготовьте текст или референс", "Получите аудио и план клипа"),
        model_ids=("suno-music", "kling-video", "speech-studio"),
        tags=("музыка", "вокал", "клип"),
        icon="🎵",
    ),
    TelegramScenario(
        id="telegram-medical-review",
        name="AI-Медицина",
        category="medicine",
        description="Медкарта, чаты, архив и справочный разбор анализов, выписок, МРТ и КТ.",
        steps=("Откройте медицинский сценарий", "Загрузите материал или опишите задачу", "Сохраните вывод и вопросы врачу"),
        model_ids=("ai-medicine", "gpt-chat"),
        tags=("медкарта", "анализы", "архив"),
        icon="🩺",
        warning="AI не заменяет врача, диагноз и очную консультацию.",
    ),
    TelegramScenario(
        id="telegram-selfie-star",
        name="Селфи со звездой",
        category="creative",
        description="Готовый сценарий постановочного AI-селфи с выбранной знаменитостью, героем или сценой.",
        steps=("Загрузите своё фото", "Выберите сцену и персонажа", "Получите готовое AI-селфи в чате"),
        model_ids=("ai-selfie", "openai-images"),
        tags=("селфи", "персонажи", "фото"),
        icon="⭐",
        warning="Это художественная AI-сцена, а не доказательство реальной встречи или рекламной поддержки.",
    ),
    TelegramScenario(
        id="telegram-marketplace-card",
        name="Карточка товара",
        category="business",
        description="Подготовка описания, преимуществ, инфографики и контента для маркетплейса.",
        steps=("Загрузите фото и характеристики", "Выберите площадку и стиль", "Получите комплект карточки"),
        model_ids=("gpt-chat", "openai-images"),
        tags=("карточка", "инфографика", "Ozon", "WB"),
        icon="🛍️",
    ),
)

_BY_ID = {item.id: item for item in TELEGRAM_SCENARIOS}


def get_scenario(scenario_id: str | None) -> TelegramScenario | None:
    if not scenario_id:
        return None
    return _BY_ID.get(str(scenario_id).strip())


def list_public_scenarios(
    *,
    category: str | None = None,
    query: str | None = None,
    bot_username: str = "neyronixbot",
) -> list[dict[str, object]]:
    normalized_category = (category or "").strip().lower()
    normalized_query = (query or "").strip().lower()
    result: list[dict[str, object]] = []
    for item in TELEGRAM_SCENARIOS:
        haystack = " ".join((item.id, item.name, item.description, *item.tags)).lower()
        if normalized_category and item.category != normalized_category:
            continue
        if normalized_query and normalized_query not in haystack:
            continue
        result.append(item.public(bot_username))
    return result


def scenario_categories() -> list[dict[str, str]]:
    return [
        {"id": "all", "label": "Все сценарии"},
        {"id": "creative", "label": "Творчество"},
        {"id": "video", "label": "Видео"},
        {"id": "business", "label": "Бизнес"},
        {"id": "work", "label": "Работа"},
        {"id": "medicine", "label": "Медицина"},
    ]
