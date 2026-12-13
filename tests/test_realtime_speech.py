import base64
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock
from app.services.realtime_speech import collect, direct_key, speech_bytes, to_mp3

class Socket:
    def __init__(self, events):
        self.events=iter(events)
        self.sent=[]
    def send(self,data):
        self.sent.append(json.loads(data))
    def recv(self,timeout):
        return json.dumps(next(self.events))

def events(text="Привет мир", status="completed", pcm=b"\0\0"*2400):
    return [{"type":"session.updated"},
            {"type":"response.created","response":{"id":"r"}},
            {"type":"response.output_audio.delta","response_id":"r","delta":base64.b64encode(pcm).decode()},
            {"type":"response.output_audio_transcript.done","response_id":"r","transcript":text},
            {"type":"response.done","response":{"id":"r","status":status}}]

class RealtimeSpeechTests(unittest.TestCase):
    def test_exact_script_and_voice(self):
        ws=Socket(events())
        self.assertEqual(len(collect(ws,"Привет, мир!","nova",advertising=True)),4800)
        self.assertEqual(ws.sent[0]["session"]["audio"]["output"]["voice"],"coral")
        self.assertEqual(ws.sent[0]["session"]["max_output_tokens"],4096)
        self.assertEqual(ws.sent[1]["item"]["content"][0]["text"],"Привет, мир!")
        self.assertEqual(len(ws.sent),3)

    def test_reject_changed_script_and_partial_result(self):
        for e in (events("Другая фраза"),events(status="incomplete"),events(pcm=b""),events(pcm=b"x")):
            with self.assertRaises(RuntimeError):
                collect(Socket(e),"Привет мир","alloy")

    def test_no_fallback_after_realtime_failure(self):
        legacy=Mock()
        with patch.dict(os.environ,{"WEB_SPEECH_MODE":"realtime"}), patch("app.services.realtime_speech.realtime_speech",side_effect=RuntimeError("test")):
            with self.assertRaises(RuntimeError):
                speech_bytes(legacy,model="tts-1",voice="alloy",text="Привет")
            legacy.audio.speech.create.assert_not_called()

    def test_legacy_is_unchanged(self):
        client=Mock()
        client.audio.speech.create.return_value=SimpleNamespace(content=b"test")
        with patch.dict(os.environ,{"WEB_SPEECH_MODE":"legacy"}):
            self.assertEqual(speech_bytes(client,model="tts-1",voice="alloy",text="Привет"),b"test")
        client.audio.speech.create.assert_called_once_with(model="tts-1",voice="alloy",input="Привет",response_format="mp3",timeout=120)

    def test_no_proxy_credentials(self):
        with patch.dict(os.environ,{"OPENAI_API_KEY":"test","OPENAI_BASE_URL":"https://example.com/v1"},clear=True):
            with self.assertRaises(RuntimeError):
                direct_key()
        with patch.dict(os.environ,{"OPENAI_API_KEY":"test","OPENAI_BASE_URL":"https://example.com/v1","OPENAI_TTS_KEY":"dedicated"},clear=True):
            self.assertEqual(direct_key(),"dedicated")

    def test_mp3_encoding(self):
        data=to_mp3(b"\0\0"*24000)
        self.assertGreater(len(data),1000)
