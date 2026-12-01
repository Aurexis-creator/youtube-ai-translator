"""Provider registry.

Maps provider names to implementations. The application never imports a
concrete provider directly; everything goes through this registry, so
adding or switching providers is a one-line change.
"""

from __future__ import annotations

import logging

from core.errors import ConfigurationError
from core.transcription.base import TranscriptionProvider
from core.translation.base import TranslationProvider

logger = logging.getLogger(__name__)

TRANSCRIPTION_PROVIDERS = ("airouter", "custom")
TRANSLATION_PROVIDERS = ("airouter", "custom")


def build_transcription_provider(name: str, settings) -> TranscriptionProvider:
    """Create a transcription provider by name from application settings."""
    if name == "airouter":
        from providers.transcription.airouter import AirRouterTranscriptionProvider

        model = settings.airouter_transcription_model or settings.airouter_combo
        if not model:
            raise ConfigurationError(
                "AIROUTER_COMBO is not set (required for the 'airouter' transcription "
                "provider). Set AIROUTER_COMBO in backend/.env — see .env.example."
            )
        return AirRouterTranscriptionProvider(
            base_url=settings.airouter_base_url,
            api_key=settings.airouter_api_key,
            model=model,
            mode=settings.airouter_transcription_mode,
            max_retries=settings.provider_max_retries,
        )
    if name == "custom":
        from providers.transcription.custom import CustomTranscriptionProvider

        if not settings.custom_transcription_url:
            raise ConfigurationError(
                "CUSTOM_TRANSCRIPTION_URL is not set (required for the 'custom' transcription provider)."
            )
        return CustomTranscriptionProvider(
            endpoint=settings.custom_transcription_url,
            headers=settings.custom_transcription_headers,
            max_retries=settings.provider_max_retries,
        )
    raise ConfigurationError(
        f"Unknown transcription provider '{name}'. Available: {', '.join(TRANSCRIPTION_PROVIDERS)}"
    )


def build_translation_provider(name: str, settings) -> TranslationProvider:
    """Create a translation provider by name from application settings."""
    if name == "airouter":
        from providers.translation.airouter import AirRouterTranslationProvider

        model = settings.airouter_translation_model or settings.airouter_combo
        if not model:
            raise ConfigurationError(
                "AIROUTER_COMBO is not set (required for the 'airouter' translation "
                "provider). Set AIROUTER_COMBO in backend/.env — see .env.example."
            )
        return AirRouterTranslationProvider(
            base_url=settings.airouter_base_url,
            api_key=settings.airouter_api_key,
            model=model,
            system_prompt=settings.translation_prompt or None,
            glossary=settings.glossary_list,
            max_retries=settings.provider_max_retries,
        )
    if name == "custom":
        from providers.translation.custom import CustomTranslationProvider

        if not settings.custom_translation_url:
            raise ConfigurationError(
                "CUSTOM_TRANSLATION_URL is not set (required for the 'custom' translation provider)."
            )
        return CustomTranslationProvider(
            endpoint=settings.custom_translation_url,
            headers=settings.custom_translation_headers,
            max_retries=settings.provider_max_retries,
        )
    raise ConfigurationError(
        f"Unknown translation provider '{name}'. Available: {', '.join(TRANSLATION_PROVIDERS)}"
    )
