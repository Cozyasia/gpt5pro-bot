"""Exercise both actual service ledger implementations on isolated SQLite files."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app.db import Database
from app.models import User, AccountIdentity
from app.services.credits import CreditService
from app.services.tasks import TaskService
from app.services.welcome_migration import migrate
from app.services.shared_wallet import reserve_paid, queue_owner_task, get_intent, WalletUnavailable
from app.workers.tasks import _persist_and_settle, _settle_failure

@unittest.skipUnless(os.getenv("TEST_BOT_SOURCE"),"requires pinned Telegram checkout")
class TwoWalletContractTests(unittest.TestCase):
    def test_import_topup_capture_release_and_recovery(self):
        import sys
        sys.path.insert(0,os.environ["TEST_BOT_SOURCE"])
        from neyrobot_prod.welcome_transfer import receive
        from neyrobot_prod.web_wallet_transactions import transact
        from neyrobot_prod.shared_topup import register_route,deliver
        from neyrobot_prod.web_payment_audit import inspect_payments
        with tempfile.TemporaryDirectory() as tmp:
            remote=Path(tmp)/"bot.sqlite"
            with sqlite3.connect(remote) as c:
                c.executescript("""CREATE TABLE wallet(user_id INTEGER PRIMARY KEY,usd REAL DEFAULT 0);
                CREATE TABLE credit_ledger(tx_id TEXT PRIMARY KEY,user_id,feature,engine,provider_cost_usd,retail_usd,credits,status,metadata_json,created_ts,updated_ts);
                CREATE TABLE marketplace_topup_outbox(provider,payment_id PRIMARY KEY,user_id,credits,amount_rub,status,attempts INTEGER DEFAULT 0,last_error,delivered_ts,updated_ts);
                CREATE TABLE payment_events(provider,payment_id,provider_charge_id,kind,status);
                INSERT INTO wallet VALUES(42,5);
                INSERT INTO marketplace_topup_outbox(provider,payment_id,user_id,credits,amount_rub,status) VALUES('yookassa','invoice-1',42,1000,990,'paid_pending_delivery');""")
                register_route(c,"invoice-1",True)
            db=Database("sqlite:///"+str(Path(tmp)/"web.sqlite"))
            self.addCleanup(db.dispose)
            db.create_all()
            with db.session() as s:
                s.add(User(id=1))
                s.flush()
                s.add(AccountIdentity(user_id=1,provider="telegram",subject="42"))
            CreditService(db).ensure_welcome(1)
            lose=[True]
            def rpc(token,p):
                if p["op"]=="health":
                    return {"writes_enabled":True,"welcome_import_supported":True,"welcome_import_enabled":True}
                args=(remote,p["op"],p["telegram_user_id"],p["job"],p["credits"],lambda n:n/100)
                if p["op"].startswith("welcome-"):
                    result=receive(*args)
                    if p["op"]=="welcome-import" and lose[0]:
                        lose[0]=False
                        raise WalletUnavailable("simulated lost acknowledgement after commit")
                    return result
                return transact(*args)
            with patch.dict(os.environ,{"WEB_SHARED_WALLET_WRITE_ENABLED":"1","WEB_WELCOME_MIGRATION_ENABLED":"1","WEB_DURABLE_MEDIA_ENABLED":"0"}), patch("app.services.welcome_migration.has_owner_unlimited",return_value=True), patch("app.services.welcome_migration.call_transaction",side_effect=rpc), patch("app.services.shared_wallet.call_transaction",side_effect=rpc):
                with self.assertRaises(WalletUnavailable):
                    migrate(db,1,"token")
                self.assertEqual(migrate(db,1,"token")["credits"],100)
                self.assertEqual(CreditService(db).balance(1),0)
                self.assertTrue(deliver(remote,"invoice-1",lambda n:n/100))
                self.assertFalse(deliver(remote,"invoice-1",lambda n:n/100))
                svc=TaskService(db)
                for key,success in [("ok",True),("fail",False)]:
                    task=svc.create_task(1,"image",{},key)
                    self.assertTrue(reserve_paid(db,1,"token",task.id,25,False))
                    queue_owner_task(db,task.id,1)
                    claimed=svc.claim(task.id)
                    if success:
                        _persist_and_settle(db,claimed,{"url":"test"},"test-provider")
                        _persist_and_settle(db,claimed,{"url":"test"},"test-provider")
                    else:
                        _settle_failure(db,task.id,"test failure","test-provider")
                    self.assertEqual(get_intent(db,task.id).state,"charged" if success else "released")
                self.assertEqual(CreditService(db).balance(1),0)
            with sqlite3.connect(remote) as c:
                self.assertEqual(c.execute("SELECT usd FROM wallet WHERE user_id=42").fetchone()[0],15.75)
                self.assertEqual(c.execute("SELECT COUNT(*) FROM web_welcome_imports").fetchone()[0],1)
                self.assertEqual(c.execute("SELECT COUNT(*) FROM web_shared_topup_receipts").fetchone()[0],1)
            audit=inspect_payments(remote,"test")
            self.assertEqual(audit["shared_delivered"],1)
            self.assertEqual(audit["shared_invalid"],0)
            self.assertEqual(audit["paid_reservations"],0)
