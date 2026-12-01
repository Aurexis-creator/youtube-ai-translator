"""OpenAI-compatible translation provider.

Works with api.openai.com and with any OpenAI-compatible local server
(Ollama ``/v1``, LM Studio, vLLM, llama.cpp server...) by changing
``OPENAI_BASE_URL`` and ``OPENAI_MODEL``. An API key is optional so local
servers without authentication work too.
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from core.errors import ProviderError
from core.translation.base import TranslationProvider
from core.translation.prompts import DEFAULT_TRANSLATION_PROMPT, build_user_message

logger = logging.getLogger(__name__)


def _extract_chat_text(body: str) -> str:
    import json

    text = body.strip()
    if not text:
        raise ValueError("router returned an empty response body")

    def _content_of(message: dict) -> str:
        content = message.get("content") or ""
        if isinstance(content, list):
            content = "".join(
                p.get("text", "") for p in content if isinstance(p, dict)
            )
        return str(content)

    try:
        data = json.loads(text)
        if isinstance(data, dict) and "error" in data and "choices" not in data:
            raise ValueError(f"router error: {str(data['error'])[:300]}")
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
            pieces.append(_content_of(choice.get("delta") or choice.get("message") or {}))
    if pieces:
        return "".join(pieces).strip()
    raise ValueError(f"unrecognised router response: {text[:300]!r}")


class OpenAITranslationProvider(TranslationProvider):
    name = "openai"

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
        system_prompt: str | None = None,
        glossary: list[str] | None = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.system_prompt = system_prompt or DEFAULT_TRANSLATION_PROMPT
        self.glossary = glossary or []
        self.max_retries = max(1, max_retries)
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds, headers=headers)

    async def translate(
        self,
        text: str,
        context: list[tuple[str, str]] | None = None,
        is_final: bool = True,
        target_language: str = "fa",
    ) -> str:
        user_message = build_user_message(
            sentence=text,
            context=context,
            is_final=is_final,
            target_language=target_language,
            glossary=self.glossary,
        )
        payload = {
            "model": self.model,
            "temperature": 0.2,
            "stream": False,
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": user_message},
            ],
        }
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = await self._client.post(f"{self.base_url}/chat/completions", json=payload)
                response.raise_for_status()
                return _extract_chat_text(response.text)
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                logger.warning("translation attempt %d/%d failed: %s", attempt + 1, self.max_retries, exc)
                await asyncio.sleep(min(8.0, 0.5 * (2**attempt)))
        raise ProviderError(f"OpenAI translation failed after {self.max_retries} attempts: {last_error}")

    async def aclose(self) -> None:
        await self._client.aclose()
