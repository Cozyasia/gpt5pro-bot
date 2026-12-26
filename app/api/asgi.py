import os

from app.api.main import create_app
from app.config import RuntimeConfig
from app.db import Database


settings = RuntimeConfig.from_env()
if not settings.bot_token:
    raise RuntimeError("BOT_TOKEN is required")
if not settings.session_secret or len(settings.session_secret) < 32:
    raise RuntimeError("SESSION_SECRET must be at least 32 characters")
db = Database(settings.database_url)
db.create_all()
app = create_app(db=db, bot_token=settings.bot_token, session_secret=settings.session_secret, run_tasks=settings.run_tasks)
