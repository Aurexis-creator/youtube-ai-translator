"""Provider abstractions (speech recognition and translation)."""

from core.transcription.base import TranscriptionProvider
from core.translation.base import TranslationProvider

__all__ = ["TranscriptionProvider", "TranslationProvider"]
