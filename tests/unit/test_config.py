from app.config import (
    DEFAULT_COMET_WEB_IMAGE_EDIT_MODELS,
    DEFAULT_COMET_WEB_IMAGE_MODELS,
    DEFAULT_COMET_WEB_TEXT_MODELS,
    DEFAULT_COMET_WEB_VIDEO_MODELS,
    RuntimeConfig,
    env_bool,
    env_int,
)


def test_runtime_config_parses_shared_web_and_provider_settings(monkeypatch):
    monkeypatch.setenv("WEB_ORIGINS", "https://web.example, https://catalog.example")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-test")
    monkeypatch.setenv("ACCESS_TOKEN_TTL_S", "7200")
    monkeypatch.setenv("WEB_COMET_VIDEO_ENABLED", "true")
    monkeypatch.setenv("COMET_CATALOG_ENABLED", "true")
    monkeypatch.setenv("COMET_CATALOG_TTL_S", "300")
    monkeypatch.setenv("COMET_CATALOG_MAX_ITEMS", "350")
    monkeypatch.setenv("COMET_CATALOG_ALLOWLIST", "kling-4.0, seedance-2-5")
    monkeypatch.setenv("COMET_WEB_TEXT_MODELS", "claude-sonnet-5-5, gemini-3.8-flash")
    monkeypatch.setenv("COMET_WEB_TEXT_CREDITS", "3")
    monkeypatch.setenv("COMET_WEB_IMAGE_MODELS", "gpt-image-2.6-sunburst, seedream-5-5")
    monkeypatch.setenv("COMET_WEB_IMAGE_CREDITS", "14")
    monkeypatch.setenv("COMET_WEB_IMAGE_EDIT_MODELS", "gpt-image-2.6-sunburst")
    monkeypatch.setenv("COMET_WEB_VIDEO_MODELS", "seedance-2-5")
    monkeypatch.setenv("COMET_WEB_VIDEO_CREDITS", "45")

    config = RuntimeConfig.from_env()

    assert config.web_origins == ("https://web.example", "https://catalog.example")
    assert config.openai_model == "gpt-test"
    assert config.access_token_ttl_s == 7200
    assert config.comet_video_enabled is True
    assert config.comet_catalog_enabled is True
    assert config.comet_catalog_ttl_s == 300
    assert config.comet_catalog_max_items == 350
    assert config.comet_catalog_allowlist == ("kling-4.0", "seedance-2-5")
    assert config.comet_web_text_models == ("claude-sonnet-5-5", "gemini-3.8-flash")
    assert config.comet_web_text_credits == 3
    assert config.comet_web_image_models == ("gpt-image-2.6-sunburst", "seedream-5-5")
    assert config.comet_web_image_credits == 14
    assert config.comet_web_image_edit_models == ("gpt-image-2.6-sunburst",)
    assert config.comet_web_video_models == ("seedance-2-5",)
    assert config.comet_web_video_credits == 45


def test_invalid_flag_and_number_use_safe_defaults(monkeypatch):
    monkeypatch.setenv("NEYRONIX_TEST_BOOL", "maybe")
    monkeypatch.setenv("NEYRONIX_TEST_INT", "not-a-number")

    assert env_bool("NEYRONIX_TEST_BOOL", True) is False
    assert env_int("NEYRONIX_TEST_INT", 42) == 42


def test_default_comet_text_rooms_are_curated_and_have_multiple_vendors(monkeypatch):
    monkeypatch.delenv("COMET_WEB_TEXT_MODELS", raising=False)

    config = RuntimeConfig.from_env()

    assert config.comet_web_text_models == DEFAULT_COMET_WEB_TEXT_MODELS
    assert len(config.comet_web_text_models) >= 20
    assert {"gpt-6.2-astra", "claude-sonnet-5-5", "gemini-3.8-flash", "deepseek-v4.1-flash"}.issubset(
        config.comet_web_text_models
    )


def test_default_comet_image_rooms_use_the_shared_generations_route(monkeypatch):
    monkeypatch.delenv("COMET_WEB_IMAGE_MODELS", raising=False)

    config = RuntimeConfig.from_env()

    assert config.comet_web_image_models == DEFAULT_COMET_WEB_IMAGE_MODELS
    assert {"gpt-image-2.6-sunburst", "seedream-5-5", "qwen-image-3.0"}.issubset(
        config.comet_web_image_models
    )
    assert config.comet_web_image_edit_models == DEFAULT_COMET_WEB_IMAGE_EDIT_MODELS


def test_default_comet_video_room_is_seedance(monkeypatch):
    monkeypatch.delenv("COMET_WEB_VIDEO_MODELS", raising=False)

    config = RuntimeConfig.from_env()

    assert config.comet_web_video_models == DEFAULT_COMET_WEB_VIDEO_MODELS
    assert "seedance-2-5" in config.comet_web_video_models
