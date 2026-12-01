"""Gemini text translation provider.

Uses the configurable system prompt from ``core.translation.prompts`` and a
rolling context of previous sentences provided by the caller (the pipeline
context manager). The SDK is imported lazily and a client can be injected
for testing.
"""

from __future__ import annotations

import asyncio
import logging
import random

from core.errors import ProviderError
from core.translation.base import TranslationProvider
from core.translation.prompts import DEFAULT_TRANSLATION_PROMPT, build_user_message

logger = logging.getLogger(__name__)


class _TypesShim:
    """Minimal types shim used only when a test injects a stub client and the
    real google-genai package is not installed. Production always uses the
    real SDK types."""

    @staticmethod
    def GenerateContentConfig(**kwargs):
        from types import SimpleNamespace

        return SimpleNamespace(**kwargs)


class GeminiTranslationProvider(TranslationProvider):
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.5-flash",
        system_prompt: str | None = None,
        glossary: list[str] | None = None,
        max_retries: int = 3,
        client=None,  # optional injected client (used by tests)
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.system_prompt = system_prompt or DEFAULT_TRANSLATION_PROMPT
        self.glossary = glossary or []
        self.max_retries = max(1, max_retries)
        self._client = client
        self._client_injected = client is not None
        self._types = None

    def _ensure_client(self):
        if self._client is None:
            try:
                from google import genai
            except ImportError as exc:  # pragma: no cover - environment issue
                raise ProviderError(
                    "The 'google-genai' package is not installed. Run: pip install google-genai"
                ) from exc
            # Preview models (gemini-3-*-preview) exist only in v1beta.
            self._client = genai.Client(api_key=self.api_key, http_options={"api_version": "v1beta"})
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

    async def translate(
        self,
        text: str,
        context: list[tuple[str, str]] | None = None,
        is_final: bool = True,
        target_language: str = "fa",
    ) -> str:
        client = self._ensure_client()
        types = self._resolve_types()

        user_message = build_user_message(
            sentence=text,
            context=context,
            is_final=is_final,
            target_language=target_language,
            glossary=self.glossary,
        )
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = await client.aio.models.generate_content(
                    model=self.model,
                    contents=[user_message],
                    config=types.GenerateContentConfig(
                        system_instruction=self.system_prompt,
                        temperature=0.2,
                    ),
                )
                return (response.text or "").strip()
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                delay = min(8.0, 0.5 * (2**attempt)) + random.uniform(0, 0.4)
                logger.warning(
                    "Gemini translation attempt %d/%d failed (%s); retrying in %.1fs",
                    attempt + 1,
                    self.max_retries,
                    exc,
                    delay,
                )
                await asyncio.sleep(delay)
        raise ProviderError(f"Gemini translation failed after {self.max_retries} attempts: {last_error}")
