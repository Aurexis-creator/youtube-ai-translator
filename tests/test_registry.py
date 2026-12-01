"""Provider registry: switching providers must not touch core code."""

import pytest

from backend.config import Settings
from core.errors import ConfigurationError
from providers.registry import build_transcription_provider, build_translation_provider


def test_unknown_transcription_provider_raises():
    with pytest.raises(ConfigurationError):
        build_transcription_provider("does-not-exist", Settings())


def test_unknown_translation_provider_raises():
    with pytest.raises(ConfigurationError):
        build_translation_provider("does-not-exist", Settings())


def test_removed_providers_are_unknown():
    for name in ("gemini", "openai"):
        with pytest.raises(ConfigurationError):
            build_transcription_provider(name, Settings())
        with pytest.raises(ConfigurationError):
            build_translation_provider(name, Settings())


def test_custom_transcription_requires_url():
    with pytest.raises(ConfigurationError, match="CUSTOM_TRANSCRIPTION_URL"):
        build_transcription_provider("custom", Settings())


def test_custom_translation_requires_url():
    with pytest.raises(ConfigurationError, match="CUSTOM_TRANSLATION_URL"):
        build_translation_provider("custom", Settings())


def test_custom_providers_build_with_urls():
    settings = Settings(custom_transcription_url="http://localhost:9000/stt",
                        custom_translation_url="http://localhost:9001/translate")
    assert build_transcription_provider("custom", settings).name == "custom"
    assert build_translation_provider("custom", settings).name == "custom"


def test_airouter_requires_combo():
    with pytest.raises(ConfigurationError, match="AIROUTER_COMBO"):
        build_transcription_provider("airouter", Settings())
    with pytest.raises(ConfigurationError, match="AIROUTER_COMBO"):
        build_translation_provider("airouter", Settings())


def test_airouter_builds_with_combo_and_defaults():
    settings = Settings(airouter_api_key="kr-key", airouter_combo="my-combo")
    transcription = build_transcription_provider("airouter", settings)
    translation = build_translation_provider("airouter", settings)
    assert transcription.name == "airouter"
    assert translation.name == "airouter"
    assert transcription.base_url == "http://localhost:20128/v1"
    assert transcription.model == "my-combo"
    assert translation.model == "my-combo"
    assert transcription.mode == "chat"


def test_airouter_per_stage_model_overrides_combo():
    settings = Settings(
        airouter_combo="my-combo",
        airouter_transcription_model="provider/audio-model",
        airouter_translation_model="glm/glm-4.7",
    )
    assert build_transcription_provider("airouter", settings).model == "provider/audio-model"
    assert build_translation_provider("airouter", settings).model == "glm/glm-4.7"


def test_switching_providers_is_configuration_only():
    """Same core, different providers: build both and compare names."""
    settings = Settings(airouter_combo="c", custom_translation_url="http://localhost:9001/t")
    assert build_translation_provider("airouter", settings).name == "airouter"
    assert build_translation_provider("custom", settings).name == "custom"
