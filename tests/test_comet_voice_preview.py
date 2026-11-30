from unittest.mock import Mock, patch
import pytest
from neyrobot_prod.comet_voice_preview import prepare_comet_preview

def test_no_confirmation(tmp_path):
    client = Mock()
    assert prepare_comet_preview(tmp_path, client, "key", "voice") is None
    client.post.assert_not_called()

def test_resume_without_resubmit(tmp_path):
    client = Mock()
    with patch("neyrobot_prod.comet_voice_preview.comet_eleven_submit", return_value="task") as submit, patch("neyrobot_prod.comet_voice_preview.comet_eleven_status", return_value=None), patch("neyrobot_prod.comet_voice_preview.time.sleep"):
        for _ in range(2):
            with pytest.raises(TimeoutError):
                prepare_comet_preview(tmp_path, client, "key", "voice", confirm=True)
        submit.assert_called_once()

def test_uncertain_submission(tmp_path):
    client = Mock()
    with patch("neyrobot_prod.comet_voice_preview.comet_eleven_submit", side_effect=RuntimeError("network")) as submit:
        for _ in range(2):
            with pytest.raises(RuntimeError):
                prepare_comet_preview(tmp_path, client, "key", "voice", confirm=True)
        submit.assert_called_once()

def test_untrusted_output(tmp_path):
    client = Mock()
    with patch("neyrobot_prod.comet_voice_preview.comet_eleven_submit", return_value="task"), patch("neyrobot_prod.comet_voice_preview.comet_eleven_status", return_value="https://example.com/audio.mp3"):
        with pytest.raises(ValueError):
            prepare_comet_preview(tmp_path, client, "key", "voice", confirm=True)
    client.stream.assert_not_called()


@pytest.mark.parametrize("url", [
    "http://dnznrvs05pmza.cloudfront.net/a.mp3",
    "https://dnznrvs05pmza.cloudfront.net:8443/a.mp3",
    "https://user:password@dnznrvs05pmza.cloudfront.net/a.mp3",
])
def test_allowlisted_hostname_does_not_bypass_secure_url_validation(tmp_path, url):
    client = Mock()
    with patch("neyrobot_prod.comet_voice_preview.comet_eleven_submit", return_value="task"), patch("neyrobot_prod.comet_voice_preview.comet_eleven_status", return_value=url):
        with pytest.raises(ValueError):
            prepare_comet_preview(tmp_path, client, "key", "Maya", confirm=True)
    client.stream.assert_not_called()
