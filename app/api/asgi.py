import os

from app.api.main import create_app
from app.db import Database


database_url = os.getenv("DATABASE_URL", "sqlite:////data/neyronix-web.db")
bot_token = os.getenv("BOT_TOKEN")
session_secret = os.getenv("SESSION_SECRET")
if not bot_token:
    raise RuntimeError("BOT_TOKEN is required")
if not session_secret or len(session_secret) < 32:
    raise RuntimeError("SESSION_SECRET must be at least 32 characters")
db = Database(database_url)
db.create_all()
app = create_app(db=db, bot_token=bot_token, session_secret=session_secret, run_tasks=True)
