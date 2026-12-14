import os,json,tempfile,unittest,shutil
from pathlib import Path
from unittest.mock import patch,Mock
from decimal import Decimal
import httpx
from app.providers.suno import CometSunoClient,SunoMusicProvider,SunoTaskPending
from app.providers.comet import CometVideoSubmissionUnknown
from app.providers.video_continue import ffmpeg
from app.services.suno_acceptance_probe import exercise

class SunoAcceptanceTests(unittest.TestCase):
    def test_http_and_worker(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{
            "DATA_DIR":tmp,"WEB_DURABLE_MEDIA_ENABLED":"0","WEB_TELEGRAM_ENTITLEMENTS_ENABLED":"0","WEB_SHARED_WALLET_OWNER_PILOT":"0","WEB_SHARED_WALLET_WRITE_ENABLED":"0",
            "WEB_TARIFF_MODE":"strict","WEB_TARIFF_STRICT_KINDS":"audio",
            "WEB_VERIFIED_STAGE_COSTS_USD":json.dumps({"music:comet-suno:chirp-bluejay:job":"0.20"})},clear=True),patch("neyronix_pricing.settlement_inputs",return_value=(Decimal("6290")/Decimal("7000"),Decimal("100"))):
            source=Path(tmp)/"source.mp3"
            result=ffmpeg("-v","error","-f","lavfi","-i","sine=frequency=440:duration=2","-c:a","libmp3lame",source)
            self.assertEqual(result.returncode,0)
            client=CometSunoClient("test","https://api.cometapi.com")
            provider=SunoMusicProvider(client,data_dir=tmp)
            def download(url,path,**kwargs):
                shutil.copyfile(source,path)
                return source.stat().st_size
            with patch("app.providers.suno.httpx.post",return_value=Mock(status_code=200,json=lambda:{"id":"job-12345","status":"completed","data":[{"audio_url":"https://cdn.example.com/music.mp3"}]})) as post,patch("app.providers.suno.download_provider_video",side_effect=download):
                self.assertTrue(exercise(provider,tmp)["success"])
                self.assertEqual(post.call_count,2)
                self.assertTrue(post.call_args.kwargs["json"]["make_instrumental"])
    def test_lost_submission_no_repeat(self):
        client=CometSunoClient("test","https://api.cometapi.com")
        with patch("app.providers.suno.httpx.post",side_effect=httpx.ReadTimeout("lost")) as post:
            with self.assertRaises(CometVideoSubmissionUnknown):
                client.generate(prompt="test",lyrics="",preset="instrumental",instrumental=True,output_dir="/tmp",task_id="test")
            self.assertEqual(post.call_count,1)
    def test_invalid_mp3_is_pending_not_delivered(self):
        with tempfile.TemporaryDirectory() as tmp:
            def bad(url,path,**kwargs):
                Path(path).write_bytes(b"not audio"*1000)
                return Path(path).stat().st_size
            with patch("app.providers.suno.download_provider_video",side_effect=bad):
                with self.assertRaises(SunoTaskPending):
                    CometSunoClient._download_tracks([("https://cdn.example.com/x.mp3","Test")],tmp,"task","chirp-bluejay","job-12345")
            self.assertFalse(list(Path(tmp).glob("*.mp3")))

    def test_select_final_audio_not_preview_or_artwork(self):
        from app.providers.suno import _strings,_DIRECT_URL_KEYS
        raw={"data":[{"title":"A","stream_url":"https://cdn.example.com/live.m3u8","audio_url":"https://cdn.example.com/a.mp3","cover":{"url":"https://cdn.example.com/cover.jpg"},"download_url":"https://cdn.example.com/alternate.mp3"},{"title":"B","audioUrl":"https://cdn.example.com/b.mp3","streamUrl":"https://cdn.example.com/preview.mp3"}]}
        self.assertEqual(_strings(raw,_DIRECT_URL_KEYS),[("https://cdn.example.com/a.mp3","A"),("https://cdn.example.com/b.mp3","B")])
    def test_resume_known_id_without_paid_post(self):
        client=CometSunoClient("test","https://api.cometapi.com")
        with patch("app.providers.suno.time.sleep"),patch("app.providers.suno.httpx.post") as post,patch("app.providers.suno.httpx.get",return_value=Mock(status_code=200,json=lambda:{"status":"completed","data":[{"audio_url":"https://cdn.example.com/music.mp3"}]})) as get,patch.object(client,"_download_tracks",return_value={"tracks":[]}) as download:
            client.generate(prompt="test",lyrics="",preset="vocal_song",instrumental=False,output_dir="/tmp",task_id="test",provider_task_id="job-12345")
            post.assert_not_called()
            self.assertTrue(get.call_args.args[0].endswith("/job-12345"))
            self.assertEqual(download.call_args.args[-1],"job-12345")
