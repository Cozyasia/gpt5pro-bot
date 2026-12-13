import os
from pathlib import Path
from app.services.durable_media import ensure_local

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from app.api.dependencies import get_current_user, get_database
from app.db import Database
from app.models import GenerationTask, TaskState, User


router = APIRouter(prefix="/api/v1/selfie", tags=["selfie"])


def _file(task_id,uid,db):
    with db.session() as session:
        task = session.get(GenerationTask, task_id)
        if task is None or task.user_id != uid or task.kind != "selfie":
            raise HTTPException(status_code=404, detail="Selfie task not found")
        if task.state is not TaskState.COMPLETED or not isinstance(task.result, dict):
            raise HTTPException(status_code=409, detail="Selfie result is not ready")
        image_path = task.result.get("image_path")
        mime_type = task.result.get("mime_type") or "image/png"

    if not isinstance(image_path, str):
        raise HTTPException(status_code=404, detail="Selfie image is unavailable")
    root = (Path(os.getenv("DATA_DIR", "/tmp/neyronix-data")) / "generated").resolve()
    target = Path(image_path).resolve()
    if target != (root/str(uid)/(task_id+".png")).resolve() or not ensure_local(target,uid):
        raise HTTPException(status_code=404, detail="Selfie image is unavailable")
    ext={"image/png":"png","image/jpeg":"jpg","image/webp":"webp"}.get(mime_type)
    if not ext:
        raise HTTPException(404,"Invalid image type")
    return FileResponse(target,media_type=mime_type,filename=f"neyronix-selfie-{task_id}.{ext}",headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})


@router.get("/tasks/{task_id}/image")
def get_selfie_image(task_id:str,user:User=Depends(get_current_user),db:Database=Depends(get_database)):
    return _file(task_id,user.id,db)

@router.post("/tasks/{task_id}/download-link")
def create_download(task_id:str,request:Request,user:User=Depends(get_current_user),db:Database=Depends(get_database)):
    import base64,json,time,hmac,hashlib
    from urllib.parse import urlencode
    file=_file(task_id,user.id,db)
    encoded=base64.urlsafe_b64encode(json.dumps({"task":task_id,"sub":user.id,"exp":int(time.time())+300},separators=(",",":")).encode()).decode().rstrip("=")
    sig=hmac.new(request.app.state.token_secret.encode(),("selfie-download-v1."+encoded).encode(),hashlib.sha256).hexdigest()
    url=request.url_for("selfie_download_file",task_id=task_id)
    if url.scheme!="https" and url.hostname not in {"localhost","127.0.0.1"}:
        url=url.replace(scheme="https")
    return {"url":f"{url}?{urlencode({'token':encoded+'.'+sig})}","file_name":file.filename,"expires_in":300}

@router.get("/tasks/{task_id}/file",name="selfie_download_file")
def download_file(task_id:str,token:str,request:Request,db:Database=Depends(get_database)):
    import base64,json,time,hmac,hashlib
    try:
        if len(token)>2048:
            raise ValueError("token")
        encoded,sig=token.split(".",1)
        expected=hmac.new(request.app.state.token_secret.encode(),("selfie-download-v1."+encoded).encode(),hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig,expected):
            raise ValueError("signature")
        claims=json.loads(base64.urlsafe_b64decode(encoded+"="*(-len(encoded)%4)))
        if claims["task"]!=task_id or type(claims["sub"]) is not int or int(claims["exp"])<=int(time.time()):
            raise ValueError("claims")
    except (ValueError,TypeError,KeyError) as exc:
        raise HTTPException(403,"Invalid or expired download") from exc
    return _file(task_id,claims["sub"],db)
