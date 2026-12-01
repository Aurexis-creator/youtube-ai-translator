"""Generic HTTP transcription provider for custom/self-hosted backends.

POSTs the audio as a WAV (base64) JSON payload to a user-configured
endpoint and expects ``{"text": "..."}`` back. This makes it possible to
plug in Whisper servers (faster-whisper, whisper.cpp server, ...), a
company-internal STT service, or anything speaking this tiny contract —
without touching the core.
"""

from __future__ import annotations

import asyncio
import base64
import logging

import httpx

from core.audio.utils import pcm_to_wav_bytes
from core.errors import ProviderError
from core.transcription.base import TranscriptionProvider

logger = logging.getLogger(__name__)


class CustomTranscriptionProvider(TranscriptionProvider):
    name = "custom"

    def __init__(
        self,
        endpoint: str,
        headers: dict[str, str] | None = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.headers = headers or {}
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(1, max_retries)
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)

    async def transcribe(
        self,
        pcm: bytes,
        sample_rate: int = 16000,
        language: str = "en",
        is_final: bool = True,
    ) -> str:
        if not pcm:
            return ""
        payload = {
            "audio": base64.b64encode(pcm_to_wav_bytes(pcm, sample_rate=sample_rate)).decode("ascii"),
            "mime": "audio/wav",
            "language": language,
            "isFinal": is_final,
        }
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = await self._client.post(self.endpoint, json=payload, headers=self.headers)
                response.raise_for_status()
                data = response.json()
                return str(data.get("text", "")).strip()
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                await asyncio.sleep(min(8.0, 0.5 * (2**attempt)))
        raise ProviderError(f"Custom transcription failed after {self.max_retries} attempts: {last_error}")

    async def aclose(self) -> None:
        await self._client.aclose()
