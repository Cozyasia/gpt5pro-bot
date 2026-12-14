from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass


DEFAULT_COMET_WEB_TEXT_MODELS: tuple[str, ...] = (
    # Curated text rooms. Every entry is re-checked against Comet's public
    # catalog before the Web room is advertised as ready.
    "gpt-6.2-astra",
    "gpt-6-astra",
    "claude-opus-4-8",
    "claude-sonnet-5-5",
    "claude-fable-5-2",
    "claude-mythos-5.1",
    "gemini-4-carbon",
    "gemini-4-argon",
    "gemini-3.8-flash",
    "deepseek-v4-pro",
    "deepseek-v4.1-flash",
    "deepseek-v4-flash-vision-exp",
    "deepseek-flash",
    "grok-4.7",
    "grok-4.6",
    "qwen4-max",
    "qwen3.8-omni-flash",
    "qwen3.8-flash",
    "kimi-k3.1-pro",
    "glm-5.3-flashx",
    "mimo-v2.6-pro-ultraspeed",
)


DEFAULT_COMET_WEB_IMAGE_MODELS: tuple[str, ...] = (
    # First image-to-image/text-to-image slice. These catalog records all use
    # Comet's documented OpenAI-compatible /v1/images/generations route.
    "gpt-image-2.6-sunburst",
    "seedream-5-5",
    "qwen-image-3.0",
)


DEFAULT_COMET_WEB_IMAGE_EDIT_MODELS: tuple[str, ...] = (
    # These catalog records expose Comet's documented multipart image-edit
    # route in addition to the shared image-generation route.
    "gpt-image-2.6-sunburst",
    "qwen-image-3.0",
)


DEFAULT_COMET_WEB_VIDEO_MODELS: tuple[str, ...] = (
    # First verified Web video room. Seedance uses the shared asynchronous
    # /v1/videos route with a matching status endpoint and supports reference
    # images for image-to-video generation.
    "seedance-2-5",
)


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _billing_bridge_secret() -> str:
    explicit = _env("BILLING_BRIDGE_SECRET")
    if explicit:
        return explicit
    # Domain-separated key derived from the Telegram bot token already shared by
    # the bot and Web API; this avoids adding another Render env var.
    bot_token = _env("BOT_TOKEN") or _env("TELEGRAM_BOT_TOKEN")
    if not bot_token:
        return ""
    return hmac.new(
        bot_token.encode("utf-8"),
        b"neyronix-marketplace-topup-bridge:v1",
        hashlib.sha256,
    ).hexdigest()


def env_bool(name: str, default: bool = False) -> bool:
    value = _env(name)
    if not value:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    value = _env(name)
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    value = _env(name)
    if not value:
        return default
    try:
        return float(value)
    except ValueError:
        return default


def env_list(name: str, default: tuple[str, ...] = ()) -> tuple[str, ...]:
    value = _env(name)
    if not value:
        return default
    return tuple(item.strip() for item in value.split(",") if item.strip())


@dataclass(frozen=True)
class RuntimeConfig:
    """Typed, non-secret runtime settings; secret values remain in Render env."""

    bot_token: str
    bot_username: str
    telegram_login_client_id: str
    telegram_login_client_secret: str
    session_secret: str
    billing_bridge_secret: str
    database_url: str
    data_dir: str
    web_origins: tuple[str, ...]
    access_token_ttl_s: int
    telegram_auth_max_age_s: int
    openai_api_key: str
    openai_base_url: str
    openai_model: str
    openai_image_key: str
    openai_image_model: str
    openai_vision_model: str
    comet_api_key: str
    comet_base_url: str
    comet_image_edit_model: str
    comet_video_enabled: bool
    comet_timeout_s: float
    comet_web_text_models: tuple[str, ...]
    comet_web_text_credits: int
    comet_web_image_models: tuple[str, ...]
    comet_web_image_credits: int
    comet_web_image_edit_models: tuple[str, ...]
    comet_web_video_models: tuple[str, ...]
    comet_web_video_credits: int
    web_singing_video_enabled: bool
    web_singing_video_credits_per_stage: int
    web_public_api_url: str
    comet_catalog_enabled: bool
    comet_catalog_url: str
    comet_catalog_ttl_s: float
    comet_catalog_max_items: int
    comet_catalog_include_hidden: bool
    comet_catalog_allowlist: tuple[str, ...]
    run_tasks: bool
    redis_url: str
    rq_queue_name: str
    catalog_version: str

    @classmethod
    def from_env(cls) -> "RuntimeConfig":
        origins = env_list("WEB_ORIGINS") or env_list("WEB_ORIGIN")
        if not origins:
            origins = ("http://localhost:5173", "http://localhost:33877")
        return cls(
            bot_token=_env("BOT_TOKEN") or _env("TELEGRAM_BOT_TOKEN"),
            bot_username=_env("BOT_USERNAME", "neyronixbot"),
            telegram_login_client_id=_env("TELEGRAM_LOGIN_CLIENT_ID"),
            telegram_login_client_secret=_env("TELEGRAM_LOGIN_CLIENT_SECRET"),
            session_secret=_env("SESSION_SECRET"),
            billing_bridge_secret=_billing_bridge_secret(),
            database_url=_env("DATABASE_URL", "sqlite:////data/neyronix-web.db"),
            data_dir=_env("DATA_DIR", "/tmp/neyronix-data"),
            web_origins=origins,
            access_token_ttl_s=env_int("ACCESS_TOKEN_TTL_S", 86_400),
            telegram_auth_max_age_s=env_int("TELEGRAM_AUTH_MAX_AGE_S", 86_400),
            openai_api_key=_env("OPENAI_API_KEY"),
            openai_base_url=_env("OPENAI_BASE_URL"),
            openai_model=_env("OPENAI_MODEL", "gpt-4o-mini"),
            openai_image_key=_env("OPENAI_IMAGE_KEY"),
            openai_image_model=_env("OPENAI_IMAGE_MODEL", "gpt-image-1"),
            openai_vision_model=_env("OPENAI_VISION_MODEL", "gpt-4o-mini"),
            comet_api_key=_env("COMET_API_KEY"),
            comet_base_url=_env("COMET_BASE_URL", "https://api.cometapi.com"),
            comet_image_edit_model=_env("COMET_IMAGE_EDIT_MODEL", "gemini-2.5-flash-image"),
            comet_video_enabled=env_bool("WEB_COMET_VIDEO_ENABLED", False),
            comet_timeout_s=env_float("COMET_TIMEOUT_S", 600.0),
            comet_web_text_models=env_list(
                "COMET_WEB_TEXT_MODELS",
                DEFAULT_COMET_WEB_TEXT_MODELS,
            ),
            comet_web_text_credits=max(1, env_int("COMET_WEB_TEXT_CREDITS", 2)),
            comet_web_image_models=env_list(
                "COMET_WEB_IMAGE_MODELS",
                DEFAULT_COMET_WEB_IMAGE_MODELS,
            ),
            comet_web_image_credits=max(1, env_int("COMET_WEB_IMAGE_CREDITS", 12)),
            comet_web_image_edit_models=env_list(
                "COMET_WEB_IMAGE_EDIT_MODELS",
                DEFAULT_COMET_WEB_IMAGE_EDIT_MODELS,
            ),
            comet_web_video_models=env_list(
                "COMET_WEB_VIDEO_MODELS",
                DEFAULT_COMET_WEB_VIDEO_MODELS,
            ),
            comet_web_video_credits=max(1, env_int("COMET_WEB_VIDEO_CREDITS", 45)),
            web_singing_video_enabled=env_bool("WEB_SINGING_VIDEO_ENABLED", False),
            web_singing_video_credits_per_stage=max(1, env_int("WEB_SINGING_VIDEO_CREDITS_PER_STAGE", 45)),
            web_public_api_url=_env("WEB_PUBLIC_API_URL", "https://neyronix-web-api.onrender.com").rstrip("/"),
            comet_catalog_enabled=env_bool("COMET_CATALOG_ENABLED", False),
            comet_catalog_url=_env("COMET_CATALOG_URL", "https://api.cometapi.com/api/models"),
            comet_catalog_ttl_s=env_float("COMET_CATALOG_TTL_S", 900.0),
            comet_catalog_max_items=env_int("COMET_CATALOG_MAX_ITEMS", 500),
            comet_catalog_include_hidden=env_bool("COMET_CATALOG_INCLUDE_HIDDEN", False),
            comet_catalog_allowlist=env_list("COMET_CATALOG_ALLOWLIST"),
            run_tasks=env_bool("RUN_TASKS", True),
            redis_url=_env("REDIS_URL"),
            rq_queue_name=_env("RQ_QUEUE_NAME", "neyronix"),
            catalog_version=_env("MODEL_CATALOG_VERSION", "2026-12-04"),
        )
