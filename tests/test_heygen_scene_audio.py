import os
import shutil
import subprocess
import tempfile
import unittest

from neyrobot_prod.heygen_lipsync import attach_scene_audio


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class SceneAudioTests(unittest.TestCase):
    def test_video_contains_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            video = os.path.join(directory, "video.mp4")
            audio = os.path.join(directory, "audio.mp3")
            output = os.path.join(directory, "output.mp4")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=c=black:s=160x240:r=24:d=2", "-an",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", video], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "sine=frequency=440:duration=2", audio], check=True)
            with open(audio, "rb") as source:
                attach_scene_audio(video, source.read(), output, 2)
            streams = subprocess.check_output([
                "ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
                "-of", "csv=p=0", output,
            ], text=True).splitlines()
            self.assertCountEqual(streams, ["video", "audio"])
