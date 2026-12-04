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
    tags: tuple[str, ...]
    credits: int | None
    web_enabled: bool
    telegram_enabled: bool
    provider_model: str | None = None
    warning: str | None = None

    def public(self, providers: dict[str, Any]) -> dict[str, Any]:
        provider = providers.get(self.provider_kind)
        configured = bool(provider and getattr(provider, "available", True))
        if self.web_enabled:
            status = "ready" if configured else "not_configured"
        elif self.telegram_enabled:
            status = "telegram"
        else:
            status = "planned"
        return {
            "id": self.id,
            "name": self.name,
            "vendor": self.vendor,
            "category": self.category,
            "kind": self.kind,
            "description": self.description,
            "input_types": list(self.input_types),
            "tags": list(self.tags),
            "credits": self.credits,
            "status": status,
            "web_enabled": self.web_enabled and configured,
            "telegram_enabled": self.telegram_enabled,
            "provider_model": self.provider_model,
            "warning": self.warning,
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
        tags=("фото", "персонажи", "премьера"),
        credits=15,
        web_enabled=True,
        telegram_enabled=True,
        provider_model="gemini-2.5-flash-image",
        warning="Это художественная сцена, а не доказательство реальной встречи или рекламной поддержки.",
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
        tags=("медкарта", "архив", "чат"),
        credits=2,
        web_enabled=True,
        telegram_enabled=True,
        warning="AI не заменяет врача и не ставит диагноз.",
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
        tags=("image→video", "оживление", "портреты"),
        credits=30,
        web_enabled=False,
        telegram_enabled=True,
        provider_model="gen3a_turbo",
        warning="Web-режим подключается отдельным видео-конвейером; текущий проверенный сценарий остаётся в Telegram.",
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
        tags=("text→video", "image→video", "Reels"),
        credits=40,
        web_enabled=False,
        telegram_enabled=True,
        provider_model="kling-v1-6",
        warning="Web-режим подключается после отдельной проверки асинхронного видео-пула и стоимости.",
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
        tags=("text→video", "сцены", "фильм"),
        credits=50,
        web_enabled=False,
        telegram_enabled=True,
        provider_model="sora-2",
        warning="Текущий подтверждённый режим в Telegram ограничивает image-to-video для фото с людьми.",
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
        tags=("стили", "референсы", "промпты"),
        credits=None,
        web_enabled=False,
        telegram_enabled=True,
        warning="В текущем боте это workflow-помощник; самостоятельный Web API-адаптер ещё не включён.",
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
        tags=("голос", "диктовка", "озвучка"),
        credits=3,
        web_enabled=False,
        telegram_enabled=True,
        warning="Web audio workspace будет подключён после выделения общего STT/TTS-адаптера.",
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
) -> list[dict[str, Any]]:
    normalized_category = (category or "").strip().lower()
    normalized_query = (query or "").strip().lower()
    result: list[dict[str, Any]] = []
    for item in MODEL_DEFINITIONS:
        haystack = " ".join((item.id, item.name, item.vendor, item.description, *item.tags)).lower()
        if normalized_category and item.category != normalized_category:
            continue
        if normalized_query and normalized_query not in haystack:
            continue
        result.append(item.public(providers))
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
