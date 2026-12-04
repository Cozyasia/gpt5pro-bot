from app.config import RuntimeConfig, env_bool, env_int


def test_runtime_config_parses_shared_web_and_provider_settings(monkeypatch):
    monkeypatch.setenv("WEB_ORIGINS", "https://web.example, https://catalog.example")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-test")
    monkeypatch.setenv("ACCESS_TOKEN_TTL_S", "7200")
    monkeypatch.setenv("WEB_COMET_VIDEO_ENABLED", "true")
    monkeypatch.setenv("COMET_CATALOG_ENABLED", "true")
    monkeypatch.setenv("COMET_CATALOG_TTL_S", "300")
    monkeypatch.setenv("COMET_CATALOG_MAX_ITEMS", "350")
    monkeypatch.setenv("COMET_CATALOG_ALLOWLIST", "kling-4.0, seedance-2-5")

    config = RuntimeConfig.from_env()

    assert config.web_origins == ("https://web.example", "https://catalog.example")
    assert config.openai_model == "gpt-test"
    assert config.access_token_ttl_s == 7200
    assert config.comet_video_enabled is True
    assert config.comet_catalog_enabled is True
    assert config.comet_catalog_ttl_s == 300
    assert config.comet_catalog_max_items == 350
    assert config.comet_catalog_allowlist == ("kling-4.0", "seedance-2-5")


def test_invalid_flag_and_number_use_safe_defaults(monkeypatch):
    monkeypatch.setenv("NEYRONIX_TEST_BOOL", "maybe")
    monkeypatch.setenv("NEYRONIX_TEST_INT", "not-a-number")

    assert env_bool("NEYRONIX_TEST_BOOL", True) is False
    assert env_int("NEYRONIX_TEST_INT", 42) == 42
