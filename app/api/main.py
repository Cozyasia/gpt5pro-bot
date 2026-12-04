import os
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.db import Database
from app.services.auth import (
    InvalidTelegramAuth,
    issue_access_token,
    upsert_telegram_user,
    verify_telegram_init_data,
)
from app.api.routes import billing, catalog, chat, generations, medical, projects, selfie
from app.providers.images import ImageProvider
from app.providers.selfie import SelfieProvider
from app.providers.text import TextProvider
from app.providers.vision import VisionProvider


class TelegramLoginRequest(BaseModel):
    init_data: str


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
    app = FastAPI(title="NEYRONIX API", version=version)
    configured_origins = os.getenv("WEB_ORIGINS", os.getenv("WEB_ORIGIN", ""))
    allowed_origins = [origin.strip() for origin in configured_origins.split(",") if origin.strip()]
    if not allowed_origins:
        allowed_origins = ["http://localhost:5173", "http://localhost:33877"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.db = db
    app.state.bot_token = bot_token
    app.state.token_secret = session_secret
    app.state.providers = _build_providers()
    app.state.run_tasks = run_tasks
    app.state.storage_dir = os.getenv("DATA_DIR", "/tmp/neyronix-data")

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
        selfie_status = "ready" if selfie_provider and selfie_provider.available else "not_configured"
        return {
            "status": "ok",
            "version": version,
            "request_id": request.state.request_id,
            "selfie_status": selfie_status,
        }

    @app.post("/api/v1/auth/telegram")
    def telegram_login(request: TelegramLoginRequest) -> dict:
        try:
            identity = verify_telegram_init_data(request.init_data, bot_token)
            from app.services.auth import consume_telegram_assertion

            consume_telegram_assertion(db, request.init_data)
        except InvalidTelegramAuth as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        user = upsert_telegram_user(db, identity)
        access_token, expires_at = issue_access_token(user.id, session_secret)
        return {
            "access_token": access_token,
            "expires_at": expires_at,
            "user": {"id": user.id, "telegram_user_id": identity.telegram_user_id},
        }

    app.include_router(projects.router)
    app.include_router(chat.router)
    app.include_router(catalog.router)
    app.include_router(medical.router)
    app.include_router(selfie.router)
    app.include_router(generations.router)
    app.include_router(billing.router)

    return app


def _build_providers() -> dict:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    selfie_provider = SelfieProvider.from_env()
    if not api_key:
        return {
            "text": TextProvider(_UnavailableTextClient()),
            "image": ImageProvider(_UnavailableImageClient()),
            "medical_image": VisionProvider(_UnavailableVisionClient()),
            "selfie": selfie_provider,
        }
    from openai import OpenAI
    from app.providers.openai import OpenAIImageClient, OpenAITextClient, OpenAIVisionClient

    client = OpenAI(api_key=api_key, base_url=os.getenv("OPENAI_BASE_URL") or None)
    return {
        "text": TextProvider(OpenAITextClient(client, os.getenv("OPENAI_MODEL", "gpt-4o-mini")), provider_name="openai-text"),
        "image": ImageProvider(OpenAIImageClient(client, os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-1")), provider_name="openai-images"),
        "medical_image": VisionProvider(OpenAIVisionClient(client, os.getenv("OPENAI_VISION_MODEL", "gpt-4o-mini"))),
        "selfie": selfie_provider,
    }
