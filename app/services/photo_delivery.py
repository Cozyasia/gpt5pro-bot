"""Persist native generated images without fetching arbitrary upstream URLs."""
import base64
import io
import os
from pathlib import Path
import tempfile
from PIL import Image
from app.services.durable_media import root

def persist_native_image(output,user_id,task_id,model):
    if not isinstance(output,dict):
        raise ValueError("Invalid image result")
    value=output.get("url")
    if not isinstance(value,str) or not value.startswith("data:image/"):
        raise ValueError("Native image provider did not return embedded image bytes")
    header,sep,encoded=value.partition(",")
    if not sep or header not in {"data:image/png;base64","data:image/jpeg;base64","data:image/webp;base64"} or len(encoded)>16_777_216:
        raise ValueError("Invalid image payload")
    raw=base64.b64decode(encoded,validate=True)
    if not 0<len(raw)<=12*1024*1024:
        raise ValueError("Invalid image size")
    with Image.open(io.BytesIO(raw)) as im:
        if im.format not in {"PNG","JPEG","WEBP"} or header!="data:image/"+{"PNG":"png","JPEG":"jpeg","WEBP":"webp"}[im.format]+";base64" or not 1<=im.width*im.height<=4096*4096:
            raise ValueError("Invalid image")
        im.verify()
    with Image.open(io.BytesIO(raw)) as im:
        im.load()
        path=root()/"generated"/str(user_id)/(task_id+".png")
        path.parent.mkdir(parents=True,exist_ok=True)
        fd,name=tempfile.mkstemp(dir=path.parent,prefix=".image-")
        try:
            with os.fdopen(fd,"wb") as file:
                im.convert("RGBA" if "A" in im.getbands() else "RGB").save(file,format="PNG")
                file.flush()
                os.fsync(file.fileno())
            if Path(name).stat().st_size>60_000_000:
                raise ValueError("Image exceeds storage limit")
            os.replace(name,path)
        finally:
            Path(name).unlink(missing_ok=True)
    return {"image_path":str(path),"model":model}
