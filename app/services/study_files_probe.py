import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image,ImageDraw,ImageFont
from app.providers.base import ProviderRequest

def run(providers,mount=Path("/data")):
    if not mount.is_mount():
        raise RuntimeError("Persistent disk required")
    try:
        fd=os.open(mount/".study-files-probe-20261214-v1",os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        return
    os.close(fd)
    provider=providers["work_analysis"]
    with TemporaryDirectory() as tmp:
        doc=Path(tmp)/"problem.txt"
        doc.write_text("A rectangle is 7 cm long and 5 cm wide. Find its area.",encoding="utf-8")
        img=Path(tmp)/"problem.png"
        small=Image.new("RGB",(240,64),"white")
        ImageDraw.Draw(small).text((12,20),"8 x 6 = ?",fill="black")
        small.resize((960,256)).save(img)
        for stage,path,mime,expected in [("document",doc,"text/plain","35"),("photo",img,"image/png","48")]:
            try:
                result=provider.create(ProviderRequest("work_analysis",{
                    "work_workflow":"study_file","prompt":"Прочитай задание и реши его. Укажи числовой результат.",
                    "_work_source":{"path":str(path),"mime":mime}}))
                answer=result.output["text"]
                matched=bool(re.search(r"(?<!\d)"+expected+r"(?!\d)",answer))
                report={"stage":stage,"success":matched,"expected_answer_present":matched,"customer_wallet_writes":False,"model":provider.text_model if stage=="document" else provider.vision_model}
            except Exception as exc:
                report={"stage":stage,"success":False,"error_type":type(exc).__name__}
            print("WEB_STUDY_FILES_PROBE "+json.dumps(report,separators=(",",":")),flush=True)
