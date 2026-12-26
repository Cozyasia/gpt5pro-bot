"""Signed owner-only Character Pack relay; no provider credentials leave the bot."""
import base64
import hashlib
import hmac
import io
import json
import re
import time
from pathlib import Path
from PIL import Image, ImageOps
import httpx
import tornado.web
from .web_entitlements import bridge_mac
from .web_avatar_bridge import claim,read_job,save_job
from runway_official import RunwayOfficialClient, RunwayAPIError


def normalize(raw):
    if not 100<=len(raw)<=3_000_000:
        raise ValueError("invalid image")
    with Image.open(io.BytesIO(raw)) as im:
        if im.width*im.height>16_000_000:
            raise ValueError("image too large")
        image=ImageOps.exif_transpose(im).convert("RGB")
        image.thumbnail((1600,1600))
        out=io.BytesIO()
        image.save(out,"JPEG",quality=90)
        return out.getvalue()


def anchor_path(db_path,job):
    folder=Path(db_path).parent/"web_character_anchors"
    folder.mkdir(exist_ok=True,mode=0o700)
    return folder/(job+".jpg")


def decode(value,limit):
    if not isinstance(value,str) or len(value)>limit*4//3+8:
        raise ValueError("media too large")
    result=base64.b64decode(value,validate=True)
    if not 100<=len(result)<=limit:
        raise ValueError("invalid media")
    return result


def make_handler(token,owner_id,is_unlimited,db_path,g):
    def image_ready():
        key=g.get("OPENAI_IMAGE_KEY") or ""
        return bool(key and not key.startswith("sk-or-") and g.get("IMAGES_MODEL"))
    def video_ready():
        return bool(g.get("RUNWAY_DIRECT_ENABLED") and g.get("RUNWAY_API_KEY"))
    def owner_ready():
        return bool(owner_id and is_unlimited(owner_id,None))

    async def render_anchor(job,user,images,brief):
        digest=hashlib.sha256(b"\0".join(images)+brief.encode()).hexdigest()
        fresh,row=claim(db_path,job,user,digest)
        if not fresh:
            return anchor_status(job,user)
        try:
            prompt=("Edit image 1, the first frame of a video. Replace only the single main person with the character represented "
                "in images 2 (front face), 3 (three-quarter face), 4 (full body and wardrobe). Keep exact framing, pose, "
                "background, props, lighting and composition. Preserve the replacement character's identity, clothes and proportions. "
                "No extra people, added text or changed scenery. Direction: "+brief)
            async with httpx.AsyncClient(timeout=180,follow_redirects=False,trust_env=False) as client:
                response=await client.post((g.get("IMAGES_BASE_URL") or "https://api.openai.com/v1").rstrip("/")+"/images/edits",
                    headers={"Authorization":"Bearer "+g["OPENAI_IMAGE_KEY"]},
                    data={"model":g["IMAGES_MODEL"],"prompt":prompt,"n":"1"},
                    files=[("image[]",(f"reference-{i}.jpg",raw,"image/jpeg")) for i,raw in enumerate(images)])
            if response.status_code in {400,401,403,404,422}:
                save_job(db_path,job,user,"failed")
                return {"state":"failed"}
            response.raise_for_status()
            raw=base64.b64decode(response.json()["data"][0]["b64_json"],validate=True)
            with Image.open(io.BytesIO(images[0])) as source:
                target=source.size
            with Image.open(io.BytesIO(raw)) as result:
                if result.width*result.height>16_000_000:
                    raise ValueError("image too large")
                out=io.BytesIO()
                ImageOps.fit(result.convert("RGB"),target,Image.Resampling.LANCZOS).save(out,"JPEG",quality=92)
            file=anchor_path(db_path,job)
            temp=file.with_suffix(".partial")
            temp.write_bytes(out.getvalue())
            temp.chmod(0o600)
            temp.replace(file)
            save_job(db_path,job,user,"completed")
            return anchor_status(job,user)
        except Exception:
            save_job(db_path,job,user,"unknown")
            return {"state":"unknown"}

    def anchor_status(job,user):
        row=read_job(db_path,job,user)
        if not row:
            return {"state":"missing"}
        if row["state"]=="completed":
            path=anchor_path(db_path,job)
            if path.is_file() and path.stat().st_size<=3_000_000:
                return {"state":"completed","image":base64.b64encode(path.read_bytes()).decode()}
            return {"state":"unknown"}
        return {"state":row["state"]}

    def client():
        return RunwayOfficialClient(g["RUNWAY_API_KEY"],base_url=g["RUNWAY_BASE_URL"],
            api_version=g["RUNWAY_API_VERSION"],retry_attempts=1,upload_attempts=1,data_uri_fallback=False)

    async def render_video(job,user,anchor_job,video,brief):
        anchor=anchor_status(anchor_job,user)
        if anchor.get("state")!="completed":
            raise ValueError("approved anchor unavailable")
        keyframe=decode(anchor["image"],3_000_000)
        digest=hashlib.sha256(video+keyframe+brief.encode()).hexdigest()
        fresh,row=claim(db_path,job,user,digest)
        if not fresh:
            return {"state":row["state"]}
        try:
            async with client() as rw:
                task=await rw.create_video_to_video(video_bytes=video,video_filename="source.mp4",video_mime_type="video/mp4",
                    prompt_text=g["_hero_replacement_prompt"](brief),model=g.get("HERO_REPLACE_MODEL","aleph2"),
                    keyframe_bytes=keyframe,keyframe_filename="hero.jpg",keyframe_mime_type="image/jpeg")
            if not isinstance(task,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}",task):
                raise ValueError("invalid provider id")
            save_job(db_path,job,user,"submitted",task)
            return {"state":"submitted"}
        except RunwayAPIError as exc:
            state="failed" if exc.status_code in {400,401,402,403,404,422} else "unknown"
            save_job(db_path,job,user,state)
            return {"state":state}
        except Exception:
            save_job(db_path,job,user,"unknown")
            return {"state":"unknown"}

    async def video_status(job,user):
        row=read_job(db_path,job,user)
        if not row:
            return {"state":"missing"}
        if not row["provider_id"] or row["state"]=="failed":
            return {"state":row["state"]}
        try:
            async with client() as rw:
                data=await rw.retrieve_task(row["provider_id"])
            state=str(data.get("status","")).upper()
            if state in {"FAILED","CANCELLED","CANCELED"}:
                save_job(db_path,job,user,"failed")
                return {"state":"failed"}
            if state=="SUCCEEDED":
                output=data.get("output")
                if isinstance(output,list) and output and isinstance(output[0],str) and output[0].startswith("https://"):
                    return {"state":"completed","video_url":output[0]}
        except Exception:
            pass
        return {"state":"processing"}

    class Handler(tornado.web.RequestHandler):
        def set_default_headers(self):
            self.set_header("Cache-Control","no-store")
            self.set_header("Content-Type","application/json")
        async def post(self):
            body=self.request.body
            stamp=self.request.headers.get("X-Neyronix-Timestamp","")
            nonce=self.request.headers.get("X-Neyronix-Nonce","")
            sig=self.request.headers.get("X-Neyronix-Signature","")
            if not (token and len(body)<=22_000_000 and re.fullmatch(r"[0-9]{10}",stamp) and abs(time.time()-int(stamp))<=60
                    and re.fullmatch(r"[a-f0-9]{32}",nonce) and len(sig)==64 and hmac.compare_digest(sig,bridge_mac(token,"character-request",stamp,nonce,body))):
                self.set_status(403);self.finish({"ok":False});return
            try:
                obj=json.loads(body)
                if obj=={"op":"health"}:
                    result={"owner_ready":owner_ready(),"image_ready":image_ready(),"runway_ready":video_ready()}
                else:
                    user=obj.get("telegram_user_id")
                    ident=obj.get("job_id")
                    if not owner_ready() or type(user) is not int or user!=owner_id:
                        self.set_status(403);self.finish({"ok":False});return
                    if not isinstance(ident,str) or not re.fullmatch(r"[a-f0-9-]{36}",ident):
                        raise ValueError("invalid job")
                    op=obj.get("op")
                    brief=obj.get("brief","")
                    if not isinstance(brief,str) or len(brief)>700:
                        raise ValueError("invalid brief")
                    if op=="anchor" and image_ready():
                        images=obj.get("images")
                        if not isinstance(images,list) or len(images)!=4:
                            raise ValueError("four images required")
                        result=await render_anchor("hero-a-"+ident,user,[normalize(decode(v,3_000_000)) for v in images],brief)
                    elif op=="anchor_status":
                        result=anchor_status("hero-a-"+ident,user)
                    elif op=="video" and video_ready():
                        anchor=obj.get("anchor_id")
                        if not isinstance(anchor,str) or not re.fullmatch(r"[a-f0-9-]{36}",anchor):
                            raise ValueError("invalid anchor")
                        result=await render_video("hero-v-"+ident,user,"hero-a-"+anchor,decode(obj.get("video"),12_000_000),brief)
                    elif op=="video_status":
                        result=await video_status("hero-v-"+ident,user)
                    else:
                        raise ValueError("provider unavailable")
                data=json.dumps({"ok":True,**result},separators=(",",":")).encode()
                self.set_header("X-Neyronix-Signature",bridge_mac(token,"character-response",stamp,nonce,data))
                self.finish(data)
            except (ValueError,TypeError,KeyError):
                self.set_status(400);self.finish({"ok":False})
            except Exception:
                self.set_status(503);self.finish({"ok":False})
    return Handler
