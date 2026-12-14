from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ModelDefinition:
    id: str
    name: str
    vendor: str
    category: str
    kind: str
    provider_kind: str
    description: str
    input_types: tuple[str, ...]
    capabilities: tuple[str, ...]
    tags: tuple[str, ...]
    credits: int | None
    web_enabled: bool
    telegram_enabled: bool
    provider_model: str | None = None
    warning: str | None = None
    # Product workflows keep an internal routing definition but are rendered
    # in the separate scenario catalog instead of the model catalog.
    catalog_visible: bool = True
    source: str = "native"
    room_status: str = "ready"

    def public(self, providers: dict[str, Any]) -> dict[str, Any]:
        provider = providers.get(self.provider_kind)
        configured = bool(provider and getattr(provider, "available", True))
        if self.web_enabled:
            status = "ready" if configured else "not_configured"
        elif self.telegram_enabled:
            status = "telegram"
        else:
            status = "planned"
        web_available = self.web_enabled and configured
        channels = []
        if web_available:
            channels.append("web")
        elif self.web_enabled:
            channels.append("web_pending")
        if self.telegram_enabled:
            channels.append("telegram")
        if web_available and self.telegram_enabled:
            delivery = "web_and_telegram"
        elif web_available:
            delivery = "web"
        elif self.telegram_enabled:
            delivery = "telegram"
        else:
            delivery = "planned"
        # Advertise the model that will actually handle this Web room, not
        # the historical Telegram catalog name.
        model = self.provider_model
        credits = self.credits
        if self.provider_kind in {"image","selfie","audio"} and provider:
            actual = getattr(getattr(provider,"client",None),"model",None)
            if isinstance(actual,str) and actual:
                model = actual
            try:
                from app.services.unified_tariffs import effective_price
                from app.providers.base import ProviderRequest
                payload = {"prompt":"catalog estimate","preset":"custom"} if self.kind=="audio" else {"prompt":"catalog estimate"}
                estimate = provider.estimate_cost(ProviderRequest(self.kind,payload))
                credits = effective_price(provider,self.kind,payload,estimate.credits)
            except (ValueError,TypeError,AttributeError,RuntimeError,ArithmeticError):
                credits = None
        if not web_available or self.kind == "video":
            credits = None
        return {
            "id": self.id,
            "name": self.name,
            "vendor": self.vendor,
            "category": self.category,
            "kind": self.kind,
            "description": self.description,
            "input_types": list(self.input_types),
            "capabilities": list(self.capabilities),
            "tags": list(self.tags),
            "credits": credits,
            "status": status,
            "web_enabled": self.web_enabled and configured,
            "telegram_enabled": self.telegram_enabled,
            "channels": channels,
            "delivery": delivery,
            "provider_model": model,
            "warning": self.warning,
            "source": self.source,
            "room_status": self.room_status if web_available else status,
        }


# This is deliberately a curated layer, not a hard-coded promise of every model
# exposed by a gateway. A later catalog sync can add Comet models without changing
# the generation API or the UI contract.
MODEL_DEFINITIONS: tuple[ModelDefinition, ...] = (
    ModelDefinition(
        id="gpt-chat",
        name="GPT / NEYRONIX Chat",
        vendor="OpenAI / Comet",
        category="text",
        kind="text",
        provider_kind="text",
        description="Тексты, документы, анализ, идеи и рабочие материалы с сохранением контекста.",
        input_types=("text", "document", "image"),
        capabilities=("Текстовый чат", "Документы и скриншоты", "Контекст проекта"),
        tags=("чат", "документы", "анализ"),
        credits=1,
        web_enabled=True,
        telegram_enabled=True,
    ),
    ModelDefinition(
        id="openai-images",
        name="Images",
        vendor="OpenAI",
        category="image",
        kind="image",
        provider_kind="image",
        description="Генерация изображений по описанию и подготовка визуальных материалов.",
        input_types=("text", "image"),
        capabilities=("Text-to-image", "Редактирование изображений", "Визуалы для бренда"),
        tags=("генерация", "визуал", "редактирование"),
        credits=10,
        web_enabled=True,
        telegram_enabled=True,
        provider_model="gpt-image-1",
    ),
    ModelDefinition(
        id="ai-selfie",
        name="Селфи со звездой",
        vendor="NEYRONIX Studio",
        category="image",
        kind="selfie",
        provider_kind="selfie",
        description="Постановочное AI-селфи с выбранной знаменитостью, героем или сценой.",
        input_types=("image", "text"),
        capabilities=("Сохранение лица пользователя", "Сценические композиции", "Портрет 4:5"),
        tags=("фото", "персонажи", "премьера"),
        credits=15,
        web_enabled=True,
        telegram_enabled=True,
        provider_model="gemini-2.5-flash-image",
        warning="Это художественная сцена, а не доказательство реальной встречи или рекламной поддержки.",
        catalog_visible=False,
    ),
    ModelDefinition(
        id="ai-medicine",
        name="AI-Медицина",
        vendor="NEYRONIX Studio",
        category="specialized",
        kind="medical_image",
        provider_kind="medical_image",
        description="Медкарта, анализы, выписки, МРТ и КТ с безопасным медицинским контекстом.",
        input_types=("text", "image", "document"),
        capabilities=("Медкарта", "Чаты и архив", "Разбор документов и снимков"),
        tags=("медкарта", "архив", "чат"),
        credits=2,
        web_enabled=True,
        telegram_enabled=True,
        warning="AI не заменяет врача и не ставит диагноз.",
        catalog_visible=False,
    ),
    ModelDefinition(
        id="runway-image-video",
        name="Runway",
        vendor="Runway / Comet",
        category="video",
        kind="video",
        provider_kind="video",
        description="Оживление загруженного фото и аккуратный image-to-video для портретов и референсов.",
        input_types=("image", "text"),
        capabilities=("Image-to-video", "Портретная анимация", "Референсный кадр"),
        tags=("image→video", "оживление", "портреты"),
        credits=30,
        web_enabled=False,
        telegram_enabled=True,
        provider_model="gen3a_turbo",
        warning="Web-режим подключается отдельным видео-конвейером; текущий проверенный сценарий остаётся в Telegram.",
        room_status="planned",
    ),
    ModelDefinition(
        id="kling-video",
        name="Kling",
        vendor="Kling / Comet",
        category="video",
        kind="video",
        provider_kind="video",
        description="Динамичные короткие ролики из текста или изображения для Reels и Shorts.",
        input_types=("text", "image"),
        capabilities=("Text-to-video", "Image-to-video", "Reels и Shorts"),
        tags=("text→video", "image→video", "Reels"),
        credits=40,
        web_enabled=False,
        telegram_enabled=True,
        provider_model="kling-v1-6",
        warning="Web-режим подключается после отдельной проверки асинхронного видео-пула и стоимости.",
        room_status="planned",
    ),
    ModelDefinition(
        id="sora-2-video",
        name="Sora 2",
        vendor="OpenAI / Comet",
        category="video",
        kind="video",
        provider_kind="video",
        description="Короткие text-to-video и отдельные image-to-video сценарии с контролем формата.",
        input_types=("text",),
        capabilities=("Text-to-video", "Кинематографические сцены", "Контроль длительности"),
        tags=("text→video", "сцены", "фильм"),
        credits=50,
        web_enabled=False,
        telegram_enabled=True,
        provider_model="sora-2",
        warning="Текущий подтверждённый режим в Telegram ограничивает image-to-video для фото с людьми.",
        room_status="planned",
    ),
    ModelDefinition(
        id="seedance-video",
        name="Seedance",
        vendor="ByteDance / Comet",
        category="video",
        kind="video",
        provider_kind="video",
        description="Динамичные text-to-video и image-to-video сцены с акцентом на движение.",
        input_types=("text", "image"),
        capabilities=("Text-to-video", "Image-to-video", "Динамика камеры"),
        tags=("Seedance 2.5", "движение", "клип"),
        credits=45,
        web_enabled=False,
        telegram_enabled=True,
        provider_model="seedance-2.5",
        warning="Web-конвейер будет включён после проверки асинхронного API и лимитов.",
        room_status="planned",
    ),
    ModelDefinition(
        id="music-video-vocal-clip",
        name="Вокальный клип",
        vendor="NEYRONIX · Seedance + Kling",
        category="video",
        kind="video",
        provider_kind="singing_video",
        description="Загрузите портрет и свою песню или создайте её через Suno, выберите точный отрывок и получите вертикальный клип с синхронизацией губ.",
        input_types=("text", "image", "audio"),
        capabilities=("Свой MP3/WAV/M4A", "Создание песни через Suno", "Выбор таймкода", "15 секунд и другие длительности", "Audio-driven lip-sync"),
        tags=("вокальный клип", "припев", "таймкод", "lip-sync"),
        credits=None,
        web_enabled=True,
        telegram_enabled=True,
        provider_model="seedance-2-5",
        warning="Стоимость будет показана до запуска.",
    ),
    ModelDefinition(
        id="veo-video",
        name="Veo",
        vendor="Google / Comet",
        category="video",
        kind="video",
        provider_kind="video",
        description="Кинематографичные видео по описанию и референсу для сцен и рекламы.",
        input_types=("text", "image"),
        capabilities=("Text-to-video", "Image-to-video", "Рекламные сцены"),
        tags=("Veo", "cinematic", "реклама"),
        credits=55,
        web_enabled=False,
        telegram_enabled=True,
        provider_model="veo3.1",
        warning="Модель заведена в единый реестр; Web-запуск появится после отдельного адаптера.",
        room_status="planned",
    ),
    ModelDefinition(
        id="heygen-video",
        name="HeyGen",
        vendor="HeyGen",
        category="video",
        kind="video",
        provider_kind="video",
        description="Аватары, перевод видео, озвучка и синхронизация губ в готовом сценарии.",
        input_types=("text", "image", "video", "audio"),
        capabilities=("AI-аватар", "Перевод видео", "Lip Sync"),
        tags=("аватар", "перевод", "lip sync"),
        credits=60,
        web_enabled=False,
        telegram_enabled=True,
        provider_model="heygen",
        warning="Web-выполнение требует отдельного безопасного конвейера загрузки и выдачи MP4.",
        room_status="planned",
    ),
    ModelDefinition(
        id="suno-music",
        name="Suno",
        vendor="Suno",
        category="audio",
        kind="audio",
        provider_kind="audio",
        description="Песни с вокалом и инструментальная музыка через Suno по описанию и тексту.",
        input_types=("text",),
        capabilities=("Text-to-music", "Вокал", "Инструментал"),
        tags=("музыка", "вокал", "саундтрек"),
        credits=55,
        web_enabled=True,
        telegram_enabled=True,
        provider_model="suno",
        warning=None,
        room_status="ready",
    ),
    ModelDefinition(
        id="luma-video",
        name="Luma",
        vendor="Luma",
        category="video",
        kind="video",
        provider_kind="video",
        description="Дополнительный видео-движок для сцен и анимации после включения провайдера.",
        input_types=("text", "image"),
        capabilities=("Text-to-video", "Image-to-video", "Анимация сцен"),
        tags=("Ray", "анимация", "видео"),
        credits=45,
        web_enabled=False,
        telegram_enabled=False,
        provider_model="ray-2",
        warning="Временно не активна: не показываем как доступную генерацию до подтверждения оплаты и API.",
        room_status="planned",
    ),
    ModelDefinition(
        id="midjourney-workflow",
        name="Midjourney",
        vendor="NEYRONIX workflow",
        category="image",
        kind="image",
        provider_kind="image",
        description="Подготовка промптов, референсов и стилевых направлений для image-пайплайна.",
        input_types=("text", "image"),
        capabilities=("Референсный поиск", "Стилевые промпты", "Концепты"),
        tags=("стили", "референсы", "промпты"),
        credits=None,
        web_enabled=False,
        telegram_enabled=True,
        warning="В текущем боте это workflow-помощник; самостоятельный Web API-адаптер ещё не включён.",
        catalog_visible=False,
        room_status="planned",
    ),
    ModelDefinition(
        id="speech-studio",
        name="STT / TTS",
        vendor="OpenAI / Deepgram",
        category="audio",
        kind="audio",
        provider_kind="audio",
        description="Распознавание голоса, диктовка, озвучка и подготовка аудио для видео.",
        input_types=("text", "audio", "video"),
        capabilities=("Speech-to-text", "Text-to-speech", "Озвучка видео"),
        tags=("голос", "диктовка", "озвучка"),
        credits=3,
        web_enabled=False,
        telegram_enabled=True,
        warning="Web audio workspace будет подключён после выделения общего STT/TTS-адаптера.",
        room_status="planned",
    ),
)

_BY_ID = {item.id: item for item in MODEL_DEFINITIONS}


def get_model_definition(model_id: str | None) -> ModelDefinition | None:
    if not model_id:
        return None
    return _BY_ID.get(str(model_id).strip())


def default_model_for_kind(kind: str) -> ModelDefinition | None:
    return next((item for item in MODEL_DEFINITIONS if item.kind == kind and item.web_enabled), None)


def list_public_models(
    providers: dict[str, Any],
    *,
    category: str | None = None,
    query: str | None = None,
    comet_catalog: Any | None = None,
) -> list[dict[str, Any]]:
    normalized_category = (category or "").strip().lower()
    normalized_query = (query or "").strip().lower()
    result: list[dict[str, Any]] = []
    for item in MODEL_DEFINITIONS:
        if not item.catalog_visible:
            continue
        haystack = " ".join((item.id, item.name, item.vendor, item.description, *item.tags)).lower()
        if normalized_category and item.category != normalized_category:
            continue
        if normalized_query and normalized_query not in haystack:
            continue
        result.append(item.public(providers))
    if comet_catalog is not None:
        result.extend(comet_catalog.list_public_models(category=normalized_category, query=normalized_query))
    return result


def categories() -> list[dict[str, str]]:
    return [
        {"id": "all", "label": "Все"},
        {"id": "text", "label": "Текст"},
        {"id": "image", "label": "Изображения"},
        {"id": "video", "label": "Видео"},
        {"id": "audio", "label": "Голос"},
        {"id": "specialized", "label": "Специализированные"},
    ]
