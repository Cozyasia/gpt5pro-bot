import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.providers import music_clip as clip
from app.providers.base import ProviderRequest
from app.providers.comet import CometVideoTaskPending
from ops import web_sqlite_snapshot as snap

class DurableCheckpoints(unittest.TestCase):
    def test_restart_after_second_submission(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"cache"
            remote=Path(tmp)/"disk"
            audio=root/"assets"/"7"/"track.mp3"
            audio.parent.mkdir(parents=True)
            audio.write_bytes(b"music")
            out=root/"generated"/"7"/"job.mp4"
            calls=[]
            progress={}
            def put(path,user_id=None,*,destination=None):
                key=Path(destination or path).relative_to(root)
                target=remote/key
                target.parent.mkdir(parents=True,exist_ok=True)
                if target.is_file() and target.read_bytes()!=Path(path).read_bytes():
                    raise RuntimeError("immutable conflict")
                shutil.copyfile(path,target)
            def get(path,user_id=None):
                path=Path(path)
                if path.is_file(): return True
                target=remote/path.relative_to(root)
                if not target.is_file(): return False
                path.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(target,path)
                return True
            def generate(**kw):
                calls.append(kw.get("provider_task_id"))
                if len(calls)==1:
                    kw["on_update"]({"provider_task_id":"one","status":"completed"})
                    return {"video_url":"one"}
                if len(calls)==2:
                    kw["on_update"]({"provider_task_id":"two","status":"processing"})
                    raise CometVideoTaskPending("two","processing","disconnect")
                if kw.get("provider_task_id")!="two":
                    raise RuntimeError("duplicate")
                return {"video_url":"two"}
            def download(url,path):
                Path(path).write_bytes(url.encode())
            def assemble(scenes,audio,start,size,out):
                self.assertEqual([x.read_bytes() for x in scenes],[b"one",b"two"])
                Path(out).write_bytes(b"finished")
                return {"seconds":16}
            def notify(value):
                progress.update(value)
            from types import SimpleNamespace
            provider=clip.MusicClipProvider(SimpleNamespace(client=SimpleNamespace(generate=generate)),"test",download)
            payload={"_clip_inputs":{"audio":str(audio),"image":None,"hashes":[clip.digest(audio)]},"_clip_output":str(out),"aspect":"9:16","start":0,"scenes":["a","b"]}
            with patch.object(clip,"store",put),patch.object(clip,"ensure_local",get),patch.object(clip,"durable_enabled",return_value=True),patch.object(clip,"probe",return_value={"seconds":8}),patch.object(clip,"extract_frame",side_effect=lambda source,frame,meta:frame.write_bytes(b"ref")),patch.object(clip,"assemble",side_effect=assemble):
                with self.assertRaises(CometVideoTaskPending):
                    provider.create(ProviderRequest("music_clip",payload,notify))
                self.assertIn("checkpoint",progress)
                shutil.rmtree(out.parent)
                payload["provider_progress"]=dict(progress)
                result=provider.create(ProviderRequest("music_clip",payload,notify))
                self.assertEqual(result.output["seconds"],16)
                self.assertEqual(calls,[None,None,"two"])

class Snapshot(unittest.TestCase):
    def test_encrypted_restore_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache=Path(tmp)/"cache"
            media=Path(tmp)/"remote"
            source=Path(tmp)/"original.db"
            with sqlite3.connect(source) as db:
                db.executescript("CREATE TABLE users (id INTEGER PRIMARY KEY); INSERT INTO users VALUES (1); CREATE TABLE generation_tasks (id TEXT,state TEXT); INSERT INTO generation_tasks VALUES ('x','COMPLETED'); CREATE TABLE credit_ledger (id INTEGER,amount INTEGER); INSERT INTO credit_ledger VALUES (1,100);")
            def put(path,user_id):
                media.mkdir(exist_ok=True)
                shutil.copyfile(path,media/Path(path).name)
            def get(path,user_id):
                path.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(media/path.name,path)
                return True
            env={"DATABASE_URL":"sqlite:///"+str(source),"SESSION_SECRET":"x"*64,"WEB_DB_CUTOVER_CONFIRMED":"1"}
            import contextlib,io
            log=io.StringIO()
            with patch.dict(os.environ,env),patch.object(snap,"enabled",return_value=True),patch.object(snap,"root",return_value=cache),patch.object(snap,"store",put),patch.object(snap,"ensure_local",get):
                with contextlib.redirect_stdout(log):
                    snap.backup()
                report=json.loads(log.getvalue())
                self.assertTrue(report["verified"])
                self.assertEqual(report["counts"]["credit_ledger"],1)
                raw=(media/report["backup"]).read_bytes()
                self.assertTrue(raw.startswith(snap.MAGIC))
                self.assertNotIn(b"SQLite format 3",raw)
                # Verify ciphertext decrypts to the checked database without requiring a production mount.
                plain=snap.cipher().decrypt(raw[len(snap.MAGIC):len(snap.MAGIC)+12],raw[len(snap.MAGIC)+12:],snap.MAGIC)
                recovered=Path(tmp)/"recovered.sqlite"
                recovered.write_bytes(plain)
                self.assertEqual(snap.inspect(recovered),snap.inspect(source))
                with sqlite3.connect(source) as db:
                    db.execute("INSERT INTO generation_tasks VALUES ('active','RUNNING')")
                with self.assertRaisesRegex(RuntimeError,"Active generations"):
                    snap.backup()

if __name__=="__main__":
    unittest.main()
