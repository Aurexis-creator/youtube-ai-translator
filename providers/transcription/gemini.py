"""Gemini speech transcription provider.

Sends each audio segment to the Gemini API as inline PCM bytes and returns
the verbatim transcript. The ``google-genai`` SDK is imported lazily so the
backend can run (and be tested) without the dependency installed; a client
can also be injected directly, which the test-suite uses with a stub SDK.
"""

from __future__ import annotations

import asyncio
import logging
import random

from core.errors import ProviderError
from core.transcription.base import TranscriptionProvider

logger = logging.getLogger(__name__)

TRANSCRIPTION_PROMPT = (
    "Transcribe the speech in this audio clip verbatim in {language}. "
    "This is a segment cut from a longer video, so the clip may start or "
    "end mid-sentence: transcribe exactly what is said. Do not add speaker "
    "labels, timestamps, punctuation commentary or explanations. "
    "Output only the transcript text. If there is no speech, output nothing."
)

LANGUAGE_NAMES = {
    "en": "English",
    "fa": "Persian",
    "ar": "Arabic",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
}


class _TypesShim:
    """Minimal types shim used only when a test injects a stub client and the
    real google-genai package is not installed. Production always uses the
    real SDK types."""

    class Part:
        @staticmethod
        def from_bytes(data: bytes, mime_type: str):
            from types import SimpleNamespace

            return SimpleNamespace(data=data, mime_type=mime_type)


class GeminiTranscriptionProvider(TranscriptionProvider):
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.5-flash",
        max_retries: int = 3,
        client=None,  # optional injected client (used by tests)
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.max_retries = max(1, max_retries)
        self._client = client
        self._client_injected = client is not None
        self._types = None

    # ------------------------------------------------------------- sdk init
    def _ensure_client(self):
        if self._client is None:
            try:
                from google import genai
            except ImportError as exc:  # pragma: no cover - environment issue
                raise ProviderError(
                    "The 'google-genai' package is not installed. Run: pip install google-genai"
                ) from exc
            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def _resolve_types(self):
        if self._types is None:
            try:
                from google.genai import types as _t
            except ImportError as exc:
                if self._client_injected:
                    self._types = _TypesShim
                else:  # pragma: no cover - environment issue
                    raise ProviderError(
                        "The 'google-genai' package is not installed."
                    ) from exc
            else:
                self._types = _t
        return self._types

    # ------------------------------------------------------------ transcribe
    async def transcribe(
        self,
        pcm: bytes,
        sample_rate: int = 16000,
        language: str = "en",
        is_final: bool = True,
    ) -> str:
        client = self._ensure_client()
        types = self._resolve_types()

        if not pcm:
            return ""

        prompt = TRANSCRIPTION_PROMPT.format(language=LANGUAGE_NAMES.get(language, language))
        audio_part = types.Part.from_bytes(data=pcm, mime_type=f"audio/pcm;rate={sample_rate}")

        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = await client.aio.models.generate_content(
                    model=self.model,
                    contents=[prompt, audio_part],
                )
                return (response.text or "").strip()
            except Exception as exc:  # noqa: BLE001 - SDK raises many types
                last_error = exc
                delay = min(8.0, 0.5 * (2**attempt)) + random.uniform(0, 0.4)
                logger.warning(
                    "Gemini transcription attempt %d/%d failed (%s); retrying in %.1fs",
                    attempt + 1,
                    self.max_retries,
                    exc,
                    delay,
                )
                await asyncio.sleep(delay)
        raise ProviderError(f"Gemini transcription failed after {self.max_retries} attempts: {last_error}")
