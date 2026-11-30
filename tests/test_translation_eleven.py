import pytest
import httpx
from neyrobot_prod.translation_eleven import narrate

def test_narration_reuses_task(tmp_path):
    posts = []
    def handler(request):
        if request.method == "POST":
            posts.append(request)
            return httpx.Response(200, json={"id": "task-1"})
        if request.url.host == "api.cometapi.com":
            return httpx.Response(200, json={"status": "SUCCEEDED", "output": ["https://runwayml.com/audio.mp3"]})
        return httpx.Response(200, content=b"ID3sample")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        for _ in range(2):
            assert narrate(client, "test", "req", "James", "Привет", tmp_path) == b"ID3sample"
        with pytest.raises(RuntimeError):
            narrate(client, "test", "req", "Bernard", "Привет", tmp_path)
        with pytest.raises(ValueError):
            narrate(client, "test", "other", "Serene", "Привет", tmp_path)
    assert len(posts) == 1
