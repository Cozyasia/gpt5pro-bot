import os

from app.api.main import create_app
from app.config import RuntimeConfig
from app.db import Database


settings = RuntimeConfig.from_env()
if not settings.bot_token:
    raise RuntimeError("BOT_TOKEN is required")
if not settings.session_secret or len(settings.session_secret) < 32:
    raise RuntimeError("SESSION_SECRET must be at least 32 characters")
if os.getenv("WEB_REQUIRE_PERSISTENT_DB","").strip().lower() in {"1","true","yes","on"}:
    from pathlib import Path
    from sqlalchemy.engine import make_url
    url=make_url(settings.database_url)
    if url.get_backend_name()=="sqlite":
        if not url.database or url.database==":memory:":
            raise RuntimeError("Persistent SQLite file required")
        mount=Path("/data")
        target=Path(url.database).resolve()
        if not mount.is_mount() or not target.is_relative_to(mount):
            raise RuntimeError("Persistent database disk is not mounted")
        if not target.is_file():
            from ops.web_sqlite_snapshot import restore
            backup=os.getenv("WEB_SQLITE_RESTORE_KEY","")
            if not backup:
                raise RuntimeError("Database absent; refusing to create an empty wallet database")
            restore(backup,target)
        from ops.web_sqlite_snapshot import inspect
        inspect(target)
db = Database(settings.database_url)
db.create_all()
app = create_app(db=db, bot_token=settings.bot_token, session_secret=settings.session_secret, run_tasks=settings.run_tasks)
