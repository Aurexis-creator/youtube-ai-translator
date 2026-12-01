"""9Router translation provider.

9Router (default ``http://localhost:20128/v1``) speaks the OpenAI chat
protocol. ``model`` can be a single model id or a combo name: the router
falls back to the next model in the combo when one is rate-limited or out
of quota.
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


class AirRouterTranslationProvider(TranslationProvider):
    name = "airouter"

    def __init__(
        self,
        base_url: str = "http://localhost:20128/v1",
        api_key: str = "",
        model: str = "",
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
                if response.status_code >= 400:
                    logger.error("9Router HTTP %s: %s", response.status_code, response.text[:300])
                response.raise_for_status()
                return _extract_chat_text(response.text)
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                logger.warning("translation attempt %d/%d failed: %s", attempt + 1, self.max_retries, exc)
                await asyncio.sleep(min(8.0, 0.5 * (2**attempt)))
        raise ProviderError(f"9Router translation failed after {self.max_retries} attempts: {last_error}")

    async def aclose(self) -> None:
        await self._client.aclose()
