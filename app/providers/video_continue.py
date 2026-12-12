"""Continue an owned MP4 with Seedance, then assemble a single video."""
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path

import imageio_ffmpeg
from app.providers.base import CostEstimate, ProviderCapabilities, ProviderResult

MODEL = "seedance-2-5"
SECONDS = 8
MAX_BYTES = 25_000_000


def ffmpeg(*args, timeout=120):
    return subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-y", *map(str,args)],
                          capture_output=True, timeout=timeout)


def probe(path):
    # Force the local MP4 demuxer, with no network protocols.
    report = ffmpeg("-protocol_whitelist", "file,pipe", "-f", "mov", "-i", path, timeout=20).stderr.decode("utf-8", "replace")
    duration = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", report)
    stream = next((line for line in report.splitlines() if "Stream #" in line and "Video:" in line and "attached pic" not in line), "")
    dimensions = re.search(r"\b(\d{2,5})x(\d{2,5})\b", stream)
    if not duration or not dimensions:
        raise ValueError("Не удалось прочитать видео MP4")
    seconds = int(duration[1])*3600 + int(duration[2])*60 + float(duration[3])
    width,height = map(int,dimensions.groups())
    if not (math.isfinite(seconds) and 0.1 <= seconds <= 80 and 16 <= width <= 4096 and 16 <= height <= 4096):
        raise ValueError("Недопустимая длительность или размер видео")
    rotation = re.search(r"displaymatrix: rotation of (-?\d+(?:\.\d+)?) degrees", report)
    if rotation and round(float(rotation[1])) % 180 == 90:
        width,height = height,width
    return {"seconds": seconds, "width":width, "height":height,
            "audio":any("Stream #" in line and "Audio:" in line for line in report.splitlines())}


def source_meta(path):
    meta = probe(path)
    if not 2 <= meta["seconds"] <= 60:
        raise ValueError("Исходный MP4 должен быть длительностью от 2 до 60 секунд")
    return meta


def canvas_size(meta):
    ratio = meta["width"]/meta["height"]
    return min(((1280,720),(720,1280),(720,720)),key=lambda wh:abs(math.log(ratio/(wh[0]/wh[1]))))


def run_checked(*args, timeout=120):
    result = ffmpeg(*args,timeout=timeout)
    if result.returncode:
        raise ValueError("Не удалось обработать MP4")


def extract_frame(source, output, meta):
    run_checked("-v","error","-protocol_whitelist","file,pipe","-f","mov","-ss",max(0,meta["seconds"]-.22),
                "-i",source,"-map","0:v:0","-frames:v","1","-vf","scale=1280:1280:force_original_aspect_ratio=decrease","-q:v","2",output)
    if not output.is_file() or output.stat().st_size < 100:
        raise ValueError("Не удалось извлечь последний кадр")


def join(source, next_clip, output):
    a,b = probe(source),probe(next_clip)
    if not 4 <= b["seconds"] <= 30:
        raise ValueError("Новый фрагмент имеет некорректную длительность")
    scale=min(1,1280/max(a["width"],a["height"]))
    w,h=max(2,int(a["width"]*scale)//2*2),max(2,int(a["height"]*scale)//2*2)
    filters=[]
    audio=a["audio"] or b["audio"]
    for i,meta in enumerate((a,b)):
        filters.append(f"[{i}:v:0]setpts=PTS-STARTPTS,fps=24,scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[v{i}]")
        if audio:
            seconds=meta["seconds"]
            if meta["audio"]:
                filters.append(f"[{i}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad,atrim=duration={seconds:.6f},asetpts=PTS-STARTPTS[a{i}]")
            else:
                filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={seconds:.6f},asetpts=PTS-STARTPTS[a{i}]")
    filters.append("[v0][v1]concat=n=2:v=1:a=0[v]")
    if audio: filters.append("[a0][a1]concat=n=2:v=0:a=1[a]")
    args=["-v","error","-protocol_whitelist","file,pipe","-f","mov","-i",source,"-protocol_whitelist","file,pipe","-f","mov","-i",next_clip,
          "-filter_complex_threads","1","-filter_complex",";".join(filters),"-map","[v]"]
    if audio: args+=["-map","[a]","-c:a","aac","-b:a","128k"]
    args+=["-c:v","libx264","-threads","1","-preset","veryfast","-crf","23","-pix_fmt","yuv420p","-movflags","+faststart",output]
    run_checked(*args,timeout=180)
    final=probe(output)
    if abs(final["seconds"]-a["seconds"]-b["seconds"])>max(.35,.03*(a["seconds"]+b["seconds"])) or (audio and not final["audio"]):
        raise ValueError("Не удалось проверить итоговую сборку MP4")
    return final


class ContinuationProvider:
    def __init__(self, video_provider):
        self.video=video_provider
        self.provider_name="neyronix-video-continuation"

    @property
    def available(self):
        return self.video.available and MODEL in self.video.model_allowlist

    def capabilities(self):
        return ProviderCapabilities(frozenset({"video_continue"}),self.provider_name)

    def estimate_cost(self, request):
        return CostEstimate(self.video.credits,self.provider_name)

    def create(self,request):
        from app.providers.comet import CometVideoTaskPending
        p=request.payload
        source=Path(p["_continue_source"])
        out=Path(p["_continue_output"])
        progress=p.get("provider_progress") or {}
        provider_id=str(progress.get("provider_task_id") or "")
        meta=source_meta(source)
        width,height=canvas_size(meta)
        out.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="neyronix-continue-") as tmp:
            frame=Path(tmp)/"frame.jpg"
            next_clip=Path(tmp)/"continuation.mp4"
            if not provider_id:
                extract_frame(source,frame,meta)
            result=self.video.client.generate(model=MODEL,
                prompt="Continue the previous scene from the reference final frame, preserve the subject and setting. "+p["prompt"],
                input_reference_path=str(frame) if not provider_id else None,mime_type="image/jpeg",
                seconds=SECONDS,size=f"{width}x{height}",output_path=str(next_clip),
                provider_task_id=provider_id or None,on_update=request.on_provider_update)
            provider_id=str(result.get("provider_task_id") or provider_id)
            if not next_clip.is_file():
                raise CometVideoTaskPending(provider_id,"completed","Generated segment unavailable for assembly")
            if request.on_provider_update:
                request.on_provider_update({"provider_task_id":provider_id,"status":"assembling"})
            temporary=out.with_suffix(".partial.mp4")
            try:
                final=join(source,next_clip,temporary)
                os.replace(temporary,out)
            finally:
                temporary.unlink(missing_ok=True)
        return ProviderResult({"video_path":str(out),"model":MODEL,"seconds":final["seconds"],"size":f'{final["width"]}x{final["height"]}'})
