"""Generic HTTP translation provider for custom/self-hosted services.

POSTs ``{"text": ..., "context": [[src, tr], ...], "targetLanguage": "fa",
"isFinal": true}`` and expects ``{"translation": "..."}`` back.
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from core.errors import ProviderError
from core.translation.base import TranslationProvider

logger = logging.getLogger(__name__)


class CustomTranslationProvider(TranslationProvider):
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

    async def translate(
        self,
        text: str,
        context: list[tuple[str, str]] | None = None,
        is_final: bool = True,
        target_language: str = "fa",
    ) -> str:
        payload = {
            "text": text,
            "context": [[src, tr] for src, tr in (context or [])],
            "targetLanguage": target_language,
            "isFinal": is_final,
        }
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = await self._client.post(self.endpoint, json=payload, headers=self.headers)
                response.raise_for_status()
                data = response.json()
                return str(data.get("translation", "")).strip()
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                await asyncio.sleep(min(8.0, 0.5 * (2**attempt)))
        raise ProviderError(f"Custom translation failed after {self.max_retries} attempts: {last_error}")

    async def aclose(self) -> None:
        await self._client.aclose()
