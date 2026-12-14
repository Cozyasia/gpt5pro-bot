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


# Opt-in operator troubleshooting for one known test task. No user identifiers,
# prompt text, balance details, or credentials are emitted to service logs.
diagnostic_task=os.getenv("WEB_BILLING_DIAGNOSTIC_TASK","").strip()
if diagnostic_task:
    try:
        import uuid
        import json
        from sqlalchemy import select
        from app.models import GenerationTask, CreditReservation, SharedWalletIntent
        from app.services.telegram_entitlements import account_entitlement
        uuid.UUID(diagnostic_task)
        with db.session() as session:
            task=session.get(GenerationTask,diagnostic_task)
            if task is None:
                report={"found":False}
            else:
                reservation=session.scalar(select(CreditReservation).where(CreditReservation.task_id==task.id))
                intent=session.get(SharedWalletIntent,task.id)
                report={"found":True,"task_state":task.state.value,"quoted_credits":reservation.credits if reservation else None,
                        "reservation_state":reservation.state.value if reservation else None,"shared_wallet":intent.state if intent else None}
                uid=task.user_id
        if report["found"]:
            try:
                entitlement=account_entitlement(db,uid,settings.bot_token)
                report["owner"]=entitlement.get("owner") is True
                report["pilot"]=entitlement.get("pilot") is True
                report["unlimited"]=entitlement.get("unlimited") is True
            except Exception:
                report["entitlement_unavailable"]=True
        print("WEB_BILLING_DIAGNOSTIC "+json.dumps(report,separators=(",",":")),flush=True)
    except Exception as exc:
        print("WEB_BILLING_DIAGNOSTIC unavailable:"+type(exc).__name__,flush=True)


# Explicit operator-selected task only; the journal keeps retries idempotent.
refund_task=os.getenv("WEB_REFUND_TEST_TASK","").strip()
if refund_task:
    try:
        import uuid
        from app.services.test_credit_refund import refund_test_credit
        uuid.UUID(refund_task)
        print("WEB_TEST_REFUND "+refund_test_credit(db,refund_task),flush=True)
    except Exception as exc:
        print("WEB_TEST_REFUND unavailable:"+type(exc).__name__,flush=True)


# Opt-in deployment preflight. Reports only readiness booleans, never
# payment IDs, balances, credentials or per-account data. No wallet writes.
if os.getenv("WEB_PAYMENT_RECONCILE_ON_START", "").strip().lower() in {"1", "true", "yes", "on"}:
    try:
        import json
        from app.services.payment_reconciliation import audit
        report = audit(db, settings.bot_token)
        print("WEB_PAYMENT_RECONCILIATION " + json.dumps(report, separators=(",", ":")), flush=True)
    except Exception as exc:
        print("WEB_PAYMENT_RECONCILIATION unavailable:" + type(exc).__name__, flush=True)


# Explicit, one-shot synthetic speech probe. Only the fixed sentence is sent.
# Atomic marker on the persistent disk prevents repeats on service restarts.
if os.getenv("WEB_REALTIME_SPEECH_SMOKE","").strip() == "20261213-v1":
    try:
        from pathlib import Path
        from app.services.realtime_speech import realtime_speech, direct_key
        mount = Path("/data")
        if not mount.is_mount():
            raise RuntimeError("Persistent disk required for one-shot probe")
        direct_key()
        marker = mount / ".realtime-speech-smoke-20261213-v1"
        try:
            fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            print("WEB_REALTIME_SPEECH_SMOKE already_attempted", flush=True)
        else:
            os.close(fd)
            data = realtime_speech("Нейроникс. Проверка русской озвучки.", "alloy", timeout=20)
            print("WEB_REALTIME_SPEECH_SMOKE success:" + str(bool(data)), flush=True)
    except Exception as exc:
        print("WEB_REALTIME_SPEECH_SMOKE unavailable:" + type(exc).__name__, flush=True)


if os.getenv("WEB_IMAGE_SMOKE","").strip()=="20261213-v1":
    try:
        from app.services.image_smoke import run
        run(settings,app.state.providers)
    except Exception as exc:
        print("WEB_IMAGE_SMOKE unavailable:"+type(exc).__name__,flush=True)


if os.getenv("WEB_PROVIDER_COST_PROBE","").strip()=="20261213-v1":
    try:
        from app.services.provider_cost_probe import run
        run(settings,app.state.providers)
    except Exception as exc:
        print("WEB_PROVIDER_COST_PROBE unavailable:"+type(exc).__name__,flush=True)


if os.getenv("WEB_MARKETPLACE_FULL_PROBE","").strip()=="20261213-v1":
    from threading import Thread
    def _marketplace_full_probe():
        try:
            from app.services.marketplace_full_probe import run
            run(settings,app.state.providers)
        except Exception as exc:
            print("WEB_MARKETPLACE_FULL_PROBE unavailable:"+type(exc).__name__,flush=True)
    Thread(target=_marketplace_full_probe,name="marketplace-full-probe",daemon=True).start()


if os.getenv("WEB_WALLET_MIGRATION_AUDIT","").strip()=="1":
    try:
        import json
        from app.services.wallet_migration_inventory import inventory
        print("WEB_WALLET_MIGRATION_AUDIT "+json.dumps(inventory(db),separators=(",",":")),flush=True)
        from app.services.welcome_credit_plan import plan
        print("WEB_WELCOME_CREDIT_PLAN "+json.dumps(plan(db),separators=(",",":")),flush=True)
    except Exception as exc:
        print("WEB_WALLET_MIGRATION_AUDIT unavailable:"+type(exc).__name__,flush=True)


if os.getenv("WEB_TEXT_CONTEXT_PROBE","")=="20261214-v1":
    from threading import Thread
    def _text_context_probe():
        try:
            from app.services.text_context_probe import run
            run(app.state.providers)
        except Exception as exc:
            print("WEB_TEXT_CONTEXT_PROBE unavailable:"+type(exc).__name__,flush=True)
    Thread(target=_text_context_probe,name="text-context-probe",daemon=True).start()


if os.getenv("WEB_STUDY_FILES_PROBE","")=="20261214-v1":
    from threading import Thread
    def _study_files_probe():
        try:
            from app.services.study_files_probe import run
            run(app.state.providers)
        except Exception as exc:
            print("WEB_STUDY_FILES_PROBE unavailable:"+type(exc).__name__,flush=True)
    Thread(target=_study_files_probe,name="study-files-probe",daemon=True).start()


if os.getenv("WEB_PHOTO_STUDIO_PROBE","")=="20261214-v1":
    from pathlib import Path
    from threading import Thread
    def _photo_probe():
        import subprocess,sys
        try:
            mount=Path("/data")
            if not mount.is_mount():
                raise RuntimeError("Persistent disk required")
            try:
                fd=os.open(mount/".photo-studio-probe-20261214-v1",os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            except FileExistsError:
                return
            os.close(fd)
            subprocess.run([sys.executable,"-u","-m","app.services.photo_studio_probe"],timeout=240,check=True)
        except Exception as exc:
            print("WEB_PHOTO_ACCEPTANCE_SUMMARY unavailable:"+type(exc).__name__,flush=True)
    Thread(target=_photo_probe,name="photo-studio-probe",daemon=True).start()


if os.getenv("WEB_SELFIE_ACCEPTANCE_PROBE","")=="20261214-v1":
    from pathlib import Path
    from threading import Thread
    def _selfie_probe():
        import subprocess,sys
        try:
            mount=Path("/data")
            if not mount.is_mount(): raise RuntimeError("Persistent disk required")
            try: fd=os.open(mount/".selfie-acceptance-20261214-v1",os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            except FileExistsError: return
            os.close(fd)
            subprocess.run([sys.executable,"-u","-m","app.services.selfie_acceptance_probe"],timeout=240,check=True)
        except Exception as exc:
            print("WEB_SELFIE_ACCEPTANCE unavailable:"+type(exc).__name__,flush=True)
    Thread(target=_selfie_probe,name="selfie-acceptance",daemon=True).start()


if os.getenv("WEB_SUNO_ACCEPTANCE_PROBE","")=="20261214-v1":
    from pathlib import Path
    from threading import Thread
    def _suno_probe():
        import subprocess,sys
        try:
            mount=Path("/data")
            if not mount.is_mount(): raise RuntimeError("Persistent disk required")
            try: fd=os.open(mount/".suno-acceptance-20261214-v1",os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            except FileExistsError: return
            os.close(fd)
            subprocess.run([sys.executable,"-u","-m","app.services.suno_acceptance_probe"],timeout=720,check=True)
        except Exception as exc:
            print("WEB_SUNO_ACCEPTANCE_SUMMARY unavailable:"+type(exc).__name__,flush=True)
    Thread(target=_suno_probe,name="suno-acceptance",daemon=True).start()
