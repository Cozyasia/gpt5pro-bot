"""Remote immutable media persistence on the existing NEYRONIX disk."""
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

import httpx
from app.services.telegram_entitlements import bridge_mac

BASE="https://neyronix-bot-staging.onrender.com/internal/web-media/"
MAX_BYTES=60_000_000

class StorageUnavailable(RuntimeError):
    pass

def enabled():
    return os.getenv("WEB_DURABLE_MEDIA_ENABLED","").strip().lower() in {"1","true","yes","on"}

def root():
    return Path(os.getenv("DATA_DIR","/tmp/neyronix-data")).resolve()

def file_hash(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            digest.update(chunk)
    return digest.hexdigest()

def key_for(path,user_id=None):
    path=Path(path).resolve()
    rel=path.relative_to(root())
    if len(rel.parts)<3 or rel.parts[0] not in {"assets","generated"} or not rel.parts[1].isdigit():
        raise ValueError("Invalid media path")
    if user_id is not None and rel.parts[1]!=str(user_id):
        raise ValueError("Media ownership mismatch")
    return rel.as_posix()

def signed(method,key,digest="",length="0"):
    token=os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or ""
    if not token:
        raise StorageUnavailable("Не настроена защищённая связь с хранилищем")
    stamp=str(int(time.time()))
    nonce=secrets.token_hex(16)
    body=json.dumps([method,key,digest,length],separators=(",",":")).encode()
    return token,stamp,nonce,{"X-Neyronix-Timestamp":stamp,"X-Neyronix-Nonce":nonce,
        "X-Neyronix-Digest":digest,"X-Neyronix-Length":length,
        "X-Neyronix-Signature":bridge_mac(token,"storage-request",stamp,nonce,body)}

def verify_json(response,token,stamp,nonce):
    response.raise_for_status()
    expected=bridge_mac(token,"storage-response",stamp,nonce,response.content)
    if not hmac.compare_digest(response.headers.get("X-Neyronix-Signature",""),expected):
        raise ValueError("Invalid storage signature")
    return response.json()

def status():
    token,stamp,nonce,headers=signed("GET","status")
    try:
        response=httpx.get(BASE+"status",headers=headers,timeout=12,follow_redirects=False,trust_env=False)
        return verify_json(response,token,stamp,nonce)
    except (httpx.HTTPError,ValueError) as exc:
        raise StorageUnavailable("Хранилище недоступно") from exc

def store(path,user_id=None,*,destination=None):
    if not enabled():
        return
    path=Path(path).resolve()
    key=key_for(destination or path,user_id)
    try:
        size=path.stat().st_size
        if not 1<=size<=MAX_BYTES:
            raise ValueError("Недопустимый размер файла")
        digest=file_hash(path)
        token,stamp,nonce,headers=signed("PUT",key,digest,str(size))
        headers["Content-Length"]=str(size)
        headers["Content-Type"]="application/octet-stream"
        with path.open("rb") as f:
            response=httpx.put(BASE+quote(key,safe="/"),headers=headers,content=f,timeout=120,follow_redirects=False,trust_env=False)
        data=verify_json(response,token,stamp,nonce)
        if data.get("ok") is not True or data.get("sha256")!=digest or data.get("size")!=size:
            raise ValueError("Storage did not confirm file")
    except (OSError,httpx.HTTPError,ValueError) as exc:
        raise StorageUnavailable("Не удалось подтвердить сохранение файла на постоянном диске") from exc

def ensure_local(path,user_id=None):
    path=Path(path).resolve()
    try:
        key_for(path,user_id)
    except ValueError:
        return False
    if path.is_file():
        return True
    if not enabled():
        return False
    temporary=None
    try:
        key=key_for(path,user_id)
        token,stamp,nonce,headers=signed("GET",key)
        with httpx.stream("GET",BASE+quote(key,safe="/"),headers=headers,timeout=120,follow_redirects=False,trust_env=False) as response:
            if response.status_code==404:
                return False
            response.raise_for_status()
            length=response.headers.get("Content-Length","")
            digest=response.headers.get("X-Neyronix-Digest","")
            if not length.isdigit() or not 1<=int(length)<=MAX_BYTES or len(digest)!=64:
                raise ValueError("Invalid metadata")
            meta=json.dumps([key,digest,length],separators=(",",":")).encode()
            if not hmac.compare_digest(response.headers.get("X-Neyronix-Signature",""),bridge_mac(token,"storage-file",stamp,nonce,meta)):
                raise ValueError("Invalid signature")
            path.parent.mkdir(parents=True,exist_ok=True)
            fd,name=tempfile.mkstemp(prefix=".restore-",dir=path.parent)
            temporary=Path(name)
            actual=hashlib.sha256()
            count=0
            with os.fdopen(fd,"wb") as file:
                for chunk in response.iter_bytes():
                    count+=len(chunk)
                    if count>int(length):
                        raise ValueError("File exceeds declared size")
                    file.write(chunk)
                    actual.update(chunk)
                file.flush()
                os.fsync(file.fileno())
            if count!=int(length) or actual.hexdigest()!=digest:
                raise ValueError("Invalid file digest")
            os.replace(temporary,path)
            return True
    except (OSError,httpx.HTTPError,ValueError):
        return False
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)

def media_paths(output):
    """Only explicit provider-produced local media fields, never client URLs."""
    if not isinstance(output,dict):
        return []
    paths=[]
    for field in ("video_path","image_path","audio_path"):
        if isinstance(output.get(field),str):
            paths.append(output[field])
    for field in ("tracks","images"):
        items=output.get(field)
        if isinstance(items,list):
            paths.extend(item["path"] for item in items if isinstance(item,dict) and isinstance(item.get("path"),str))
    return list(dict.fromkeys(paths))

def persist_output(output,user_id):
    if not enabled():
        return
    for raw in media_paths(output):
        path=Path(raw).resolve()
        key_for(path,user_id)
        if not ensure_local(path,user_id):
            raise StorageUnavailable("Файл результата отсутствует; повторный запуск модели заблокирован")
        store(path,user_id)
