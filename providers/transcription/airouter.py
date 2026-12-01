"""9Router transcription provider (OpenAI-compatible protocols).

9Router (http://localhost:20128/v1) exposes an OpenAI-compatible API in
front of many providers. Two upstream shapes are supported, selected with
``AIROUTER_TRANSCRIPTION_MODE``:

- ``chat`` (default): sends the audio clip as an OpenAI multimodal
  ``input_audio`` content part through ``/chat/completions``. This works
  when the model behind the router accepts audio;
  text-only coding models will reject it.
- ``transcriptions``: posts a WAV file to ``/audio/transcriptions``
  (OpenAI Whisper-style multipart endpoint), for Whisper-compatible
  backends wired into the router.

The audio is wrapped in a WAV container (PCM16 mono) so both paths get a
self-describing file instead of raw PCM bytes.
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

VALID_MODES = ("chat", "transcriptions")


def _extract_chat_text(body: str) -> str:
    """Extract text from a chat-completions body.

    Handles a normal JSON response and an SSE stream (``data: {...}`` lines),
    which some routers return even when ``stream`` is false. Raises a clear
    error (with a body snippet) when the body is empty or unrecognised.
    """
    import json

    text = body.strip()
    if not text:
        raise ValueError("9Router returned an empty response body")

    def _content_of(message: dict) -> str:
        content = message.get("content") or ""
        if isinstance(content, list):  # some backends return content parts
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        return str(content)

    try:
        data = json.loads(text)
        if isinstance(data, dict) and "error" in data and "choices" not in data:
            raise ValueError(f"9Router error: {str(data['error'])[:300]}")
        return _content_of(data["choices"][0]["message"]).strip()
    except json.JSONDecodeError:
        pass

    pieces: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            chunk = json.loads(payload)
        except json.JSONDecodeError:
            continue
        for choice in chunk.get("choices", []):
            piece = choice.get("delta") or choice.get("message") or {}
            pieces.append(_content_of(piece))
    if pieces:
        return "".join(pieces).strip()
    raise ValueError(f"Unrecognised 9Router response: {text[:300]!r}")


class AirRouterTranscriptionProvider(TranscriptionProvider):
    name = "airouter"

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        model: str = "",
        mode: str = "chat",
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.mode = mode if mode in VALID_MODES else "chat"
        if self.mode != mode:
            logger.warning("Unknown transcription mode '%s', falling back to 'chat'", mode)
        self.max_retries = max(1, max_retries)
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds, headers=self._headers)

    # ------------------------------------------------------------ transcribe
    async def transcribe(
        self,
        pcm: bytes,
        sample_rate: int = 16000,
        language: str = "en",
        is_final: bool = True,
    ) -> str:
        if not pcm:
            return ""
        wav = pcm_to_wav_bytes(pcm, sample_rate=sample_rate)
        prompt = TRANSCRIPTION_PROMPT.format(language=LANGUAGE_NAMES.get(language, language))

        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                if self.mode == "chat":
                    return await self._transcribe_chat(wav, prompt)
                return await self._transcribe_endpoint(wav, language)
            except Exception as exc:  # noqa: BLE001 - httpx raises many types
                last_error = exc
                delay = min(8.0, 0.5 * (2**attempt))
                logger.warning(
                    "9Router transcription attempt %d/%d failed (%s); retrying in %.1fs",
                    attempt + 1,
                    self.max_retries,
                    exc,
                    delay,
                )
                await asyncio.sleep(delay)
        raise ProviderError(
            f"9Router transcription failed after {self.max_retries} attempts: {last_error}"
        )

    # --------------------------------------------------------------- modes
    async def _transcribe_chat(self, wav: bytes, prompt: str) -> str:
        """OpenAI multimodal chat: audio as an ``input_audio`` content part."""
        payload = {
            "model": self.model,
            "temperature": 0.0,
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "input_audio",
                            "input_audio": {
                                "data": base64.b64encode(wav).decode("ascii"),
                                "format": "wav",
                            },
                        },
                    ],
                }
            ],
        }
        response = await self._client.post(
            f"{self.base_url}/chat/completions", json=payload, headers=self._headers
        )
        response.raise_for_status()
        return _extract_chat_text(response.text)

    async def _transcribe_endpoint(self, wav: bytes, language: str) -> str:
        """OpenAI Whisper-style multipart ``/audio/transcriptions``."""
        files = {"file": ("audio.wav", wav, "audio/wav")}
        data = {"model": self.model}
        if language:
            data["language"] = language
        response = await self._client.post(
            f"{self.base_url}/audio/transcriptions",
            files=files,
            data=data,
            headers=self._headers,
        )
        response.raise_for_status()
        return str(response.json().get("text", "")).strip()

    async def aclose(self) -> None:
        await self._client.aclose()
