from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.config import RuntimeConfig
from app.db import Database
from app.services.auth import (
    InvalidTelegramAuth,
    issue_access_token,
    upsert_telegram_user,
    verify_telegram_init_data,
)
from app.services.telegram_oidc import (
    TelegramLoginProviderUnavailable,
    consume_telegram_login_code_challenge,
    consume_telegram_login_nonce,
    create_telegram_login_code_challenge,
    create_telegram_login_nonce,
    exchange_telegram_oidc_code,
    verify_telegram_oidc_id_token,
)
from app.api.routes import billing, catalog, chat, generations, marketplace, medical, music, projects, scenarios, selfie, work
from app.providers.images import ImageProvider
from app.providers.comet import (
    CometImageProvider,
    CometOpenAIImageClient,
    CometOpenAITextClient,
    CometOpenAIVideoClient,
    CometTextProvider,
    CometVideoProvider,
)
from app.providers.selfie import SelfieProvider
from app.providers.marketplace import MarketplaceProvider
from app.providers.suno import suno_provider_from_env
from app.providers.singing_video import SingingVideoProvider
from app.providers.text import TextProvider
from app.providers.vision import VisionProvider
from app.providers.work_tools import WorkAnalysisProvider, WorkSpeechProvider
from app.providers.video_continue import ContinuationProvider
from app.providers.video_translation import TranslationProvider
from app.providers.avatar import AvatarProvider
from app.providers.character import CharacterProvider
from app.providers.music_clip import MusicClipProvider
from app.services.comet_catalog import CometCatalog


class TelegramLoginRequest(BaseModel):
    init_data: str


class TelegramOidcLoginRequest(BaseModel):
    id_token: str
    nonce: str


class TelegramOidcCodeLoginRequest(BaseModel):
    code: str
    state: str
    nonce: str
    code_verifier: str


class _UnavailableTextClient:
    available = False
    def generate(self, prompt: str) -> str:
        raise RuntimeError("Text provider is not configured")


class _UnavailableImageClient:
    available = False
    def generate(self, prompt: str) -> dict:
        raise RuntimeError("Image provider is not configured")


class _UnavailableVisionClient:
    available = False

    def generate(self, prompt: str, image_b64: str, mime_type: str) -> str:
        raise RuntimeError("Vision provider is not configured")


def create_app(
    db: Database,
    bot_token: str,
    session_secret: str | None = None,
    version: str = "0.1.0",
    run_tasks: bool = False,
) -> FastAPI:
    if not bot_token or not bot_token.strip():
        raise ValueError("bot token is required")
    if not session_secret or len(session_secret.strip()) < 32:
        raise ValueError("session secret must be at least 32 characters")
    # FastAPI 0.165+ enables native OpenTelemetry auto-configuration by
    # default. The hosting runtime currently provides only the API and not a
    # compatible OTEL logger provider; leaving it enabled turns every request
    # into a 500 before our route handler runs. Keep telemetry opt-in until the
    # exporter/runtime versions are pinned together.
    app = FastAPI(
        title="NEYRONIX API",
        version=version,
        telemetry={"auto_configure": False},
    )
    settings = RuntimeConfig.from_env()
    allowed_origins = list(settings.web_origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
    app.state.db = db
    app.state.bot_token = bot_token
    app.state.token_secret = session_secret
    app.state.config = settings
    app.state.providers = _build_providers(settings)
    _register_translation(app.state.providers, settings, session_secret)
    app.state.comet_catalog = CometCatalog(
        enabled=settings.comet_catalog_enabled,
        url=settings.comet_catalog_url,
        ttl_s=settings.comet_catalog_ttl_s,
        max_items=settings.comet_catalog_max_items,
        include_hidden=settings.comet_catalog_include_hidden,
        allowlist=settings.comet_catalog_allowlist,
        web_text_models=settings.comet_web_text_models,
        api_key_configured=bool(settings.comet_api_key),
        web_text_credits=settings.comet_web_text_credits,
        web_image_models=settings.comet_web_image_models,
        web_image_credits=settings.comet_web_image_credits,
        web_image_edit_models=settings.comet_web_image_edit_models,
        web_video_models=settings.comet_web_video_models,
        web_video_credits=settings.comet_web_video_credits,
        web_video_enabled=settings.comet_video_enabled,
    )
    app.state.run_tasks = run_tasks
    app.state.storage_dir = settings.data_dir

    @app.middleware("http")
    async def correlation_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    @app.get("/api/v1/health")
    def health(request: Request) -> dict[str, str]:
        selfie_provider = app.state.providers.get("selfie")
        comet_text_provider = app.state.providers.get("comet_text")
        comet_image_provider = app.state.providers.get("comet_image")
        comet_video_provider = app.state.providers.get("comet_video")
        suno_music_provider = app.state.providers.get("audio")
        singing_video_provider = app.state.providers.get("singing_video")
        selfie_status = "ready" if selfie_provider and selfie_provider.available else "not_configured"
        comet_text_status = "ready" if comet_text_provider and comet_text_provider.available else "not_configured"
        comet_image_status = "ready" if comet_image_provider and comet_image_provider.available else "not_configured"
        comet_video_status = "ready" if comet_video_provider and comet_video_provider.available else "not_configured"
        suno_music_status = "ready" if suno_music_provider and suno_music_provider.available else "not_configured"
        singing_video_status = "ready" if singing_video_provider and singing_video_provider.available else "not_configured"
        return {
            "status": "ok",
            "version": version,
            "request_id": request.state.request_id,
            "selfie_status": selfie_status,
            "comet_text_status": comet_text_status,
            "comet_image_status": comet_image_status,
            "comet_video_status": comet_video_status,
            "suno_music_status": suno_music_status,
            "singing_video_status": singing_video_status,
        }

    @app.post("/api/v1/auth/telegram")
    def telegram_login(request: TelegramLoginRequest) -> dict:
        try:
            identity = verify_telegram_init_data(request.init_data, bot_token, settings.telegram_auth_max_age_s)
            from app.services.auth import consume_telegram_assertion

            consume_telegram_assertion(db, request.init_data)
        except InvalidTelegramAuth as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        user = upsert_telegram_user(db, identity)
        access_token, expires_at = issue_access_token(user.id, session_secret, settings.access_token_ttl_s)
        return {
            "access_token": access_token,
            "expires_at": expires_at,
            "user": {"id": user.id, "telegram_user_id": identity.telegram_user_id},
        }

    @app.post("/api/v1/auth/telegram/oidc/challenge")
    def telegram_oidc_login_challenge(request: Request) -> dict[str, str]:
        client_id = settings.telegram_login_client_id
        if not client_id:
            raise HTTPException(
                status_code=503,
                detail="Вход через Telegram ещё не настроен на сайте.",
            )
        if settings.telegram_login_client_secret:
            origin = request.headers.get("origin", "").rstrip("/")
            allowed_origins = {item.rstrip("/") for item in settings.web_origins}
            if origin not in allowed_origins:
                raise HTTPException(
                    status_code=403,
                    detail="Вход через Telegram недоступен для этого домена.",
                )
            redirect_uri = f"{origin}/app"
            state, nonce = create_telegram_login_code_challenge(db, redirect_uri)
            return {
                "client_id": client_id,
                "nonce": nonce,
                "state": state,
                "flow": "authorization_code",
                "redirect_uri": redirect_uri,
            }
        nonce = create_telegram_login_nonce(db)
        return {"client_id": client_id, "nonce": nonce, "flow": "popup"}

    @app.post("/api/v1/auth/telegram/oidc")
    def telegram_oidc_login(request: TelegramOidcLoginRequest) -> dict:
        client_id = settings.telegram_login_client_id
        if not client_id:
            raise HTTPException(
                status_code=503,
                detail="Вход через Telegram ещё не настроен на сайте.",
            )
        try:
            identity = verify_telegram_oidc_id_token(
                request.id_token,
                client_id,
                request.nonce,
            )
            consume_telegram_login_nonce(db, request.nonce)
        except TelegramLoginProviderUnavailable as exc:
            raise HTTPException(
                status_code=503,
                detail="Сервис проверки Telegram временно недоступен.",
            ) from exc
        except InvalidTelegramAuth as exc:
            raise HTTPException(
                status_code=401,
                detail="Не удалось подтвердить вход через Telegram.",
            ) from exc
        user = upsert_telegram_user(db, identity)
        access_token, expires_at = issue_access_token(
            user.id,
            session_secret,
            settings.access_token_ttl_s,
        )
        return {
            "access_token": access_token,
            "expires_at": expires_at,
            "user": {"id": user.id, "telegram_user_id": identity.telegram_user_id},
        }

    @app.post("/api/v1/auth/telegram/oidc/exchange")
    def telegram_oidc_code_login(request: Request, payload: TelegramOidcCodeLoginRequest) -> dict:
        client_id = settings.telegram_login_client_id
        client_secret = settings.telegram_login_client_secret
        if not client_id or not client_secret:
            raise HTTPException(
                status_code=503,
                detail="Вход через Telegram ещё не настроен на сайте.",
            )
        origin = request.headers.get("origin", "").rstrip("/")
        allowed_origins = {item.rstrip("/") for item in settings.web_origins}
        if origin not in allowed_origins:
            raise HTTPException(
                status_code=403,
                detail="Вход через Telegram недоступен для этого домена.",
            )
        redirect_uri = f"{origin}/app"
        try:
            consume_telegram_login_code_challenge(
                db,
                payload.state,
                payload.nonce,
                redirect_uri,
            )
            id_token = exchange_telegram_oidc_code(
                payload.code,
                client_id,
                client_secret,
                redirect_uri,
                payload.code_verifier,
            )
            identity = verify_telegram_oidc_id_token(
                id_token,
                client_id,
                payload.nonce,
            )
        except TelegramLoginProviderUnavailable as exc:
            raise HTTPException(
                status_code=503,
                detail="Сервис проверки Telegram временно недоступен.",
            ) from exc
        except InvalidTelegramAuth as exc:
            raise HTTPException(
                status_code=401,
                detail="Не удалось подтвердить вход через Telegram.",
            ) from exc
        user = upsert_telegram_user(db, identity)
        access_token, expires_at = issue_access_token(
            user.id,
            session_secret,
            settings.access_token_ttl_s,
        )
        return {
            "access_token": access_token,
            "expires_at": expires_at,
            "user": {"id": user.id, "telegram_user_id": identity.telegram_user_id},
        }

    app.include_router(projects.router)
    app.include_router(chat.router)
    app.include_router(catalog.router)
    app.include_router(scenarios.router)
    app.include_router(medical.router)
    app.include_router(selfie.router)
    app.include_router(generations.router)
    app.include_router(marketplace.router)
    app.include_router(music.router)
    app.include_router(billing.router)
    app.include_router(work.router)

    return app


def _build_providers(settings: RuntimeConfig | None = None) -> dict:
    settings = settings or RuntimeConfig.from_env()
    api_key = settings.openai_api_key
    selfie_provider = SelfieProvider.from_env()
    comet_text_provider = CometTextProvider(
        CometOpenAITextClient(
            settings.comet_api_key,
            settings.comet_base_url,
            settings.comet_timeout_s,
        ),
        model_allowlist=settings.comet_web_text_models,
        credits=settings.comet_web_text_credits,
    )
    comet_image_provider = CometImageProvider(
        CometOpenAIImageClient(
            settings.comet_api_key,
            settings.comet_base_url,
            settings.comet_timeout_s,
        ),
        model_allowlist=settings.comet_web_image_models,
        edit_model_allowlist=settings.comet_web_image_edit_models,
        credits=settings.comet_web_image_credits,
    )
    comet_video_client = CometOpenAIVideoClient(
        settings.comet_api_key,
        settings.comet_base_url,
        settings.comet_timeout_s,
    )
    comet_video_provider = CometVideoProvider(
        comet_video_client,
        model_allowlist=settings.comet_web_video_models,
        credits=settings.comet_web_video_credits,
        enabled=settings.comet_video_enabled,
    )
    marketplace_provider = MarketplaceProvider(
        comet_image_provider.client,
        model_allowlist=settings.comet_web_image_models,
        edit_model_allowlist=settings.comet_web_image_edit_models,
        credits=settings.comet_web_image_credits,
        data_dir=settings.data_dir,
        video_client=comet_video_client,
        video_model_allowlist=settings.comet_web_video_models,
        video_credits=settings.comet_web_video_credits,
        video_enabled=settings.comet_video_enabled,
    )
    suno_music_provider = suno_provider_from_env(
        settings.comet_api_key,
        settings.comet_base_url,
        settings.comet_timeout_s,
        settings.data_dir,
    )
    singing_video_provider = SingingVideoProvider(
        CometOpenAIVideoClient(
            settings.comet_api_key,
            settings.comet_base_url,
            settings.comet_timeout_s,
        ),
        model_allowlist=settings.comet_web_video_models,
        enabled=settings.web_singing_video_enabled,
        media_secret=settings.session_secret,
        public_api_url=settings.web_public_api_url,
        credits_per_stage=settings.web_singing_video_credits_per_stage,
    )
    if not api_key:
        return {
            "text": TextProvider(_UnavailableTextClient()),
            "image": ImageProvider(_UnavailableImageClient()),
            "medical_image": VisionProvider(_UnavailableVisionClient()),
            "work_analysis": WorkAnalysisProvider(None, settings.openai_model, settings.openai_vision_model),
            "work_speech": WorkSpeechProvider(None),
            "selfie": selfie_provider,
            "comet_text": comet_text_provider,
            "comet_image": comet_image_provider,
            "comet_video": comet_video_provider,
            "video_continue": ContinuationProvider(comet_video_provider),
            "marketplace": marketplace_provider,
            "audio": suno_music_provider,
            "singing_video": singing_video_provider,
        }
    from openai import OpenAI
    from app.providers.openai import OpenAIImageClient, OpenAITextClient, OpenAIVisionClient

    client = OpenAI(api_key=api_key, base_url=settings.openai_base_url or None)
    return {
        "text": TextProvider(OpenAITextClient(client, settings.openai_model), provider_name="openai-text"),
        "image": ImageProvider(OpenAIImageClient(client, settings.openai_image_model), provider_name="openai-images"),
        "medical_image": VisionProvider(OpenAIVisionClient(client, settings.openai_vision_model)),
        "work_analysis": WorkAnalysisProvider(client, settings.openai_model, settings.openai_vision_model),
        "work_speech": WorkSpeechProvider(client),
        "selfie": selfie_provider,
        "comet_text": comet_text_provider,
        "comet_image": comet_image_provider,
        "comet_video": comet_video_provider,
        "video_continue": ContinuationProvider(comet_video_provider),
        "marketplace": marketplace_provider,
        "audio": suno_music_provider,
        "singing_video": singing_video_provider,
    }


def _register_translation(providers, settings, secret):
    import os
    from openai import OpenAI
    def client(key, base):
        return OpenAI(api_key=key, base_url=base or None, max_retries=0) if key else None
    text_client=client(settings.openai_api_key, settings.openai_base_url)
    stt=client(os.getenv("OPENAI_STT_KEY") or settings.openai_api_key, os.getenv("OPENAI_STT_BASE_URL") or settings.openai_base_url)
    tts=client(os.getenv("OPENAI_TTS_KEY") or settings.openai_api_key, os.getenv("OPENAI_TTS_BASE_URL") or settings.openai_base_url)
    common=(stt,text_client,tts,settings.openai_model,settings.comet_api_key,settings.comet_base_url,
            settings.data_dir,secret,os.getenv("WEB_TRANSLATION_PUBLIC_BASE","https://neyronix-web-api.onrender.com"))
    providers["talking_avatar"]=AvatarProvider(settings.bot_token,tts)
    providers["music_clip"]=MusicClipProvider(providers["comet_video"],settings.bot_token)
    providers["character_anchor"]=CharacterProvider(settings.bot_token,"character_anchor")
    providers["character_video"]=CharacterProvider(settings.bot_token,"character_video")
    providers["video_dub"]=TranslationProvider(*common)
    providers["video_translate_lipsync"]=TranslationProvider(*common,lip_sync=True)
    providers["video_lipsync"]=TranslationProvider(*common,lip_sync=True,direct=True)
