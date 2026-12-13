"""Restricted, signed immutable media store on the existing persistent disk."""
import hashlib
import hmac
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
import tornado.web
from .web_entitlements import bridge_mac

ROOT=Path("/data/neyronix-web-media")
MAX_BYTES=60_000_000
QUOTA=2*1024**3
FREE_RESERVE=2*1024**3

def valid_key(key):
    return bool(re.fullmatch(r"(?:assets|generated)/[0-9]{1,20}/[a-zA-Z0-9_-]{1,160}(?:/[a-zA-Z0-9_-]{1,160}){0,3}(?:\.[a-zA-Z0-9]{1,12})?",key))

def file_hash(path):
    digest=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            digest.update(chunk)
    return digest.hexdigest()

def root_ready():
    return Path("/data").is_mount() and ROOT.is_dir()

def usage():
    return sum(p.stat().st_size for p in ROOT.rglob("*") if p.is_file() and not p.is_symlink())

def make_handler(token):
    @tornado.web.stream_request_body
    class Handler(tornado.web.RequestHandler):
        def set_default_headers(self):
            self.set_header("Cache-Control","private, no-store")
            self.set_header("X-Content-Type-Options","nosniff")
        def prepare(self):
            self.tmp=None
            self.handle=None
            self.count=0
            self.hasher=hashlib.sha256()
            self.key=self.path_kwargs.get("key","")
            self.stamp=self.request.headers.get("X-Neyronix-Timestamp","")
            self.nonce=self.request.headers.get("X-Neyronix-Nonce","")
            self.digest=self.request.headers.get("X-Neyronix-Digest","")
            self.length=self.request.headers.get("X-Neyronix-Length","0")
            sig=self.request.headers.get("X-Neyronix-Signature","")
            body=json.dumps([self.request.method,self.key,self.digest,self.length],separators=(",",":")).encode()
            if not (token and re.fullmatch(r"[0-9]{10}",self.stamp) and abs(time.time()-int(self.stamp))<=60
                    and re.fullmatch(r"[a-f0-9]{32}",self.nonce) and len(sig)==64 and hmac.compare_digest(sig,bridge_mac(token,"storage-request",self.stamp,self.nonce,body))):
                raise tornado.web.HTTPError(403)
            if not Path("/data").is_mount():
                raise tornado.web.HTTPError(503)
            ROOT.mkdir(mode=0o700,exist_ok=True)
            if self.key=="status" and self.request.method=="GET":
                return
            if not valid_key(self.key):
                raise tornado.web.HTTPError(400)
            self.path=(ROOT/self.key).resolve()
            if not self.path.is_relative_to(ROOT.resolve()):
                raise tornado.web.HTTPError(400)
            if self.request.method=="PUT":
                if not self.length.isdigit() or not 1<=int(self.length)<=MAX_BYTES or not re.fullmatch(r"[a-f0-9]{64}",self.digest):
                    raise tornado.web.HTTPError(400)
                if self.request.headers.get("Content-Length")!=self.length:
                    raise tornado.web.HTTPError(400)
                if shutil.disk_usage(ROOT).free < FREE_RESERVE+int(self.length) or usage()+int(self.length)>QUOTA:
                    raise tornado.web.HTTPError(507)
                self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
                fd,name=tempfile.mkstemp(prefix=".upload-",dir=self.path.parent)
                self.tmp=Path(name)
                self.handle=os.fdopen(fd,"wb")
        def data_received(self,chunk):
            if self.handle is None:
                raise tornado.web.HTTPError(400)
            self.count+=len(chunk)
            if self.count>int(self.length):
                raise tornado.web.HTTPError(413)
            self.hasher.update(chunk)
            self.handle.write(chunk)
        def signed_json(self,data):
            raw=json.dumps(data,separators=(",",":")).encode()
            self.set_header("Content-Type","application/json")
            self.set_header("X-Neyronix-Signature",bridge_mac(token,"storage-response",self.stamp,self.nonce,raw))
            self.finish(raw)
        async def put(self,key):
            if self.handle is None or self.count!=int(self.length) or self.hasher.hexdigest()!=self.digest:
                raise tornado.web.HTTPError(400)
            self.handle.flush()
            os.fsync(self.handle.fileno())
            self.handle.close()
            self.handle=None
            if self.path.is_file():
                if self.path.stat().st_size!=self.count or file_hash(self.path)!=self.digest:
                    raise tornado.web.HTTPError(409)
            else:
                try:
                    os.link(self.tmp,self.path)
                except FileExistsError:
                    if file_hash(self.path)!=self.digest:
                        raise tornado.web.HTTPError(409)
                fd=os.open(self.path.parent,os.O_RDONLY)
                try: os.fsync(fd)
                finally: os.close(fd)
            self.signed_json({"ok":True,"sha256":self.digest,"size":self.count})
        async def get(self,key):
            if key=="status":
                self.signed_json({"mounted":root_ready(),"free_bytes":shutil.disk_usage(ROOT).free,"used_bytes":usage(),"quota_bytes":QUOTA,"reserve_bytes":FREE_RESERVE})
                return
            if not self.path.is_file() or self.path.stat().st_size>MAX_BYTES:
                raise tornado.web.HTTPError(404)
            length=str(self.path.stat().st_size)
            digest=file_hash(self.path)
            meta=json.dumps([key,digest,length],separators=(",",":")).encode()
            self.set_header("Content-Type","application/octet-stream")
            self.set_header("Content-Length",length)
            self.set_header("X-Neyronix-Digest",digest)
            self.set_header("X-Neyronix-Signature",bridge_mac(token,"storage-file",self.stamp,self.nonce,meta))
            with self.path.open("rb") as f:
                for chunk in iter(lambda:f.read(256*1024),b""):
                    self.write(chunk)
                    await self.flush()
            self.finish()
        def on_finish(self):
            self.cleanup()
        def on_connection_close(self):
            self.cleanup()
        def cleanup(self):
            if getattr(self,"handle",None):
                self.handle.close()
                self.handle=None
            if getattr(self,"tmp",None):
                self.tmp.unlink(missing_ok=True)
    return Handler
