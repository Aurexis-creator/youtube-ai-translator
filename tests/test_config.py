"""Settings parsing tests."""

from backend.config import Settings, get_settings


def test_defaults():
    settings = Settings()
    assert settings.host == "127.0.0.1"
    assert settings.port == 8765
    assert settings.source_language == "en"
    assert settings.target_language == "fa"
    assert settings.max_window_seconds == 10.0
    assert settings.context_window == 6


def test_glossary_parsing():
    settings = Settings(glossary=" Docker , API ,, Kubernetes ")
    assert settings.glossary_list == ["Docker", "API", "Kubernetes"]


def test_cors_origins_parsing():
    settings = Settings(cors_origins="chrome-extension://abc, http://localhost:8765")
    assert settings.cors_origin_list == ["chrome-extension://abc", "http://localhost:8765"]


def test_get_settings_returns_cached_instance():
    assert get_settings() is get_settings()


def test_api_keys_default_to_empty():
    settings = Settings()
    assert settings.airouter_api_key == ""
    assert settings.custom_transcription_url == ""
