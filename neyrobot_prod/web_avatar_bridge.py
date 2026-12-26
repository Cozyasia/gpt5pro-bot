"""Owner-only HeyGen relay. The provider key stays in the Telegram service."""
import base64
from contextlib import contextmanager
from functools import lru_cache
from tempfile import TemporaryDirectory
from pathlib import Path
import hashlib
import hmac
import json
import os
import re
import sqlite3
import time
from urllib.parse import quote

import httpx
import tornado.web

from .web_entitlements import bridge_mac
from .heygen_avatar_iv import _upload_asset, _value

BASE="https://api.heygen.com"


def enabled():
    return os.getenv("WEB_AVATAR_OWNER_PILOT_ENABLED","1").strip().lower() in {"1","true","yes","on"}


def key():
    return (os.getenv("HEYGEN_API_KEY") or os.getenv("HEYGEN_API_TOKEN") or "").strip()


@contextmanager
def db_connect(path):
    con=sqlite3.connect(path,timeout=10)
    con.row_factory=sqlite3.Row
    con.execute("PRAGMA busy_timeout=10000")
    con.execute("""CREATE TABLE IF NOT EXISTS web_avatar_jobs (
      job_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, digest TEXT NOT NULL,
      state TEXT NOT NULL, provider_id TEXT, updated_at INTEGER NOT NULL)""")
    try:
        with con:
            yield con
    finally:
        con.close()


def claim(path,job,user,digest):
    with db_connect(path) as con:
        con.execute("BEGIN IMMEDIATE")
        row=con.execute("SELECT * FROM web_avatar_jobs WHERE job_id=?",(job,)).fetchone()
        if row:
            if row["user_id"]!=user or row["digest"]!=digest:
                raise ValueError("conflicting job")
            return False,dict(row)
        con.execute("INSERT INTO web_avatar_jobs VALUES(?,?,?,'submitting',NULL,?)",(job,user,digest,int(time.time())))
        return True,{"state":"submitting"}


def read_job(path,job,user):
    with db_connect(path) as con:
        row=con.execute("SELECT * FROM web_avatar_jobs WHERE job_id=? AND user_id=?",(job,user)).fetchone()
        return dict(row) if row else None


def save_job(path,job,user,state,provider_id=None):
    with db_connect(path) as con:
        con.execute("UPDATE web_avatar_jobs SET state=?,provider_id=COALESCE(?,provider_id),updated_at=? WHERE job_id=? AND user_id=?",
                    (state,provider_id,int(time.time()),job,user))


async def submit(path,job,user,image,audio):
    digest=hashlib.sha256(image+b"\0"+audio).hexdigest()
    fresh,row=claim(path,job,user,digest)
    if not fresh:
        return {"state":row["state"]}
    api_key=key()
    try:
        async with httpx.AsyncClient(timeout=90,follow_redirects=False,trust_env=False) as client:
            # Existing NEYRONIX Avatar IV asset upload contract.
            image_id=await _upload_asset(client,api_key,image,"avatar.jpg")
            audio_id=await _upload_asset(client,api_key,audio,"speech.mp3")
            response=await client.post(BASE+"/v3/videos",headers={"X-Api-Key":api_key},json={
                "type":"image","image":{"type":"asset_id","asset_id":image_id},
                "audio_asset_id":audio_id,"title":"NEYRONIX AI Avatar",
                "aspect_ratio":"auto","resolution":"1080p","expressiveness":"high",
                "motion_prompt":"Natural speech, subtle facial motion and blinking. Preserve the subject's identity and appearance. No cuts, added text or invented people."})
            if response.status_code in {400,401,403,404,422}:
                save_job(path,job,user,"failed")
                return {"state":"failed"}
            if response.status_code>=400:
                raise RuntimeError("uncertain submission")
            provider_id=_value(response.json(),("video_id","id"))
            if not provider_id or not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}",provider_id):
                raise RuntimeError("missing provider id")
            save_job(path,job,user,"submitted",provider_id)
            return {"state":"submitted"}
    except Exception:
        save_job(path,job,user,"unknown")
        return {"state":"unknown"}


async def status(path,job,user):
    row=read_job(path,job,user)
    if not row:
        return {"state":"missing"}
    provider_id=row["provider_id"]
    if not provider_id or row["state"] in {"failed","unknown"}:
        return {"state":row["state"]}
    try:
        async with httpx.AsyncClient(timeout=30,follow_redirects=False,trust_env=False) as client:
            r=await client.get(BASE+"/v3/videos/"+quote(provider_id,safe=""),headers={"X-Api-Key":key()})
            r.raise_for_status()
            body=r.json()
            data=body.get("data",body)
            state=str(data.get("status") or data.get("state") or "").lower()
            if state in {"failed","error","cancelled","canceled"}:
                save_job(path,job,user,"failed")
                return {"state":"failed"}
            if state in {"completed","complete","success","succeeded"}:
                url=data.get("video_url") or data.get("url")
                if isinstance(url,str) and url.startswith("https://") and len(url)<8192:
                    return {"state":"completed","video_url":url}
            return {"state":"processing"}
    except Exception:
        return {"state":"processing"}


@lru_cache(maxsize=1)
def smoke():
    try:
        with TemporaryDirectory() as tmp:
            path=str(Path(tmp)/"test.sqlite")
            new,_=claim(path,"test-job",1,"digest")
            repeated,row=claim(path,"test-job",1,"digest")
            try:
                claim(path,"test-job",2,"digest")
                isolated=False
            except ValueError:
                isolated=True
            save_job(path,"test-job",1,"submitted","test-provider")
            saved=read_job(path,"test-job",1)
            return {"idempotent":new and not repeated and row["state"]=="submitting",
                    "owner_isolation":isolated and read_job(path,"test-job",2) is None,
                    "provider_id_persisted":saved["provider_id"]=="test-provider"}
    except Exception:
        return {"self_test":False}


def make_handler(token,owner_id,is_unlimited,db_path):
    class AvatarRelay(tornado.web.RequestHandler):
        def set_default_headers(self):
            self.set_header("Cache-Control","no-store")
            self.set_header("Content-Type","application/json")
        async def post(self):
            body=self.request.body
            stamp=self.request.headers.get("X-Neyronix-Timestamp","")
            nonce=self.request.headers.get("X-Neyronix-Nonce","")
            sig=self.request.headers.get("X-Neyronix-Signature","")
            try:
                valid=(bool(token) and len(body)<=10_000_000 and bool(re.fullmatch(r"[0-9]{10}",stamp))
                       and abs(time.time()-int(stamp))<=60 and bool(re.fullmatch(r"[a-f0-9]{32}",nonce))
                       and len(sig)==64 and hmac.compare_digest(sig,bridge_mac(token,"avatar-request",stamp,nonce,body)))
            except (TypeError,ValueError):
                valid=False
            if not valid:
                self.set_status(403);self.finish({"ok":False});return
            try:
                obj=json.loads(body)
                if obj=={"op":"health"}:
                    checks=smoke()
                    result={"ready":bool(enabled() and key() and owner_id and is_unlimited(owner_id,None)) and all(checks.values()),"checks":checks}
                else:
                    user=obj.get("telegram_user_id")
                    job=obj.get("job_id")
                    if not enabled() or not key() or type(user) is not int or user!=owner_id or not is_unlimited(user,None):
                        self.set_status(403);self.finish({"ok":False});return
                    if not isinstance(job,str) or not re.fullmatch(r"[a-fA-F0-9-]{36}",job):
                        raise ValueError("invalid job")
                    if obj.get("op")=="eligibility" and set(obj)=={"op","telegram_user_id","job_id"}:
                        result={"eligible":True}
                    elif obj.get("op")=="status" and set(obj)=={"op","telegram_user_id","job_id"}:
                        result=await status(db_path,job,user)
                    elif obj.get("op")=="submit" and set(obj)=={"op","telegram_user_id","job_id","image","audio"}:
                        image=base64.b64decode(obj["image"],validate=True)
                        audio=base64.b64decode(obj["audio"],validate=True)
                        if not 100<=len(image)<=3_000_000 or not 100<=len(audio)<=3_000_000 or image[:3]!=b"\xff\xd8\xff":
                            raise ValueError("invalid media")
                        result=await submit(db_path,job,user,image,audio)
                    else:
                        raise ValueError("invalid request")
                response=json.dumps({"ok":True,**result},separators=(",",":")).encode()
                self.set_header("X-Neyronix-Signature",bridge_mac(token,"avatar-response",stamp,nonce,response))
                self.finish(response)
            except (ValueError,TypeError,KeyError):
                self.set_status(400);self.finish({"ok":False})
            except Exception:
                self.set_status(503);self.finish({"ok":False})
    return AvatarRelay
