"""Transcription (speech-to-text) provider abstraction."""

from __future__ import annotations

from abc import ABC, abstractmethod


class TranscriptionProvider(ABC):
    """Turns a PCM16 mono audio segment into source-language text.

    Implementations must be fully async and replaceable: the core pipeline
    only depends on this interface, never on a concrete SDK.
    """

    name: str = "base"

    @abstractmethod
    async def transcribe(
        self,
        pcm: bytes,
        sample_rate: int = 16000,
        language: str = "en",
        is_final: bool = True,
    ) -> str:
        """Return the transcript of ``pcm`` (may be empty for pure silence)."""

    async def aclose(self) -> None:
        """Release any held resources (HTTP clients, sessions...)."""
        return None
