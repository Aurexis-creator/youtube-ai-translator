"""Batch translation function factory for caption mode.

The 9Router provider translates a batch of cues per chat request using a
numbered ``ID| text`` format. Answers are matched by ID, so if the model
merges or drops a line only THAT line is asked again (a small repair
request) instead of redoing - or fanning out - the whole batch. Lines the
model plainly left untranslated (still Latin script for a Persian target)
get one repair round as well.

Rate-limit / quota answers are NOT retried here: they raise
``QuotaLimitError`` (with the provider's suggested wait) and the translator
pauses every batch for that long. Any other provider (e.g. a custom HTTP
one) falls back to translating cues one by one.
"""

from __future__ import annotations

import asyncio
import logging
import re

from core.transcript.batch import (
    NUMBERED_SYSTEM_PROMPT,
    build_numbered_message,
    needs_repair,
    parse_numbered_response,
)
from core.transcript.translator import BatchFn, QuotaLimitError, translate_lines_individually
from core.translation.base import TranslationProvider

logger = logging.getLogger(__name__)

_RESET_RES = (
    re.compile(r"reset after (?:(\d+)m\s*)?(?:(\d+)s)?", re.IGNORECASE),
    re.compile(r"retryDelay\W+(\d+(?:\.\d+)?)s", re.IGNORECASE),
    re.compile(r"retry in (\d+(?:\.\d+)?)s", re.IGNORECASE),
)
_DAILY_MARKERS = ("per day", "perday", "daily", "per_day")
_QUOTA_MARKERS = ("429", "quota", "rate limit", "rate-limit", "resource_exhausted", "too many requests")


def parse_retry_after(body: str, header: str | None = None) -> float | None:
    """Seconds the provider asked us to wait, if it said so."""
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    match = _RESET_RES[0].search(body)
    if match and (match.group(1) or match.group(2)):
        return int(match.group(1) or 0) * 60 + int(match.group(2) or 0)
    for regex in _RESET_RES[1:]:
        match = regex.search(body)
        if match:
            return float(match.group(1))
    return None


def is_quota_response(status: int, body: str) -> bool:
    if status == 429:
        return True
    if status in (500, 502, 503):
        low = body.lower()
        return any(marker in low for marker in _QUOTA_MARKERS)
    return False


def build_batch_fn(provider: TranslationProvider, glossary: list[str] | None = None) -> BatchFn:
    try:
        from providers.translation.airouter import AirRouterTranslationProvider, _extract_chat_text
    except ImportError:  # httpx missing: only the fallback is usable
        AirRouterTranslationProvider = None  # type: ignore[assignment]

    if AirRouterTranslationProvider is not None and isinstance(provider, AirRouterTranslationProvider):

        async def request(lines, context, target_language) -> dict[int, str]:
            payload = {
                "model": provider.model,
                "temperature": 0.2,
                "stream": False,
                "messages": [
                    {"role": "system", "content": NUMBERED_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": build_numbered_message(lines, context, glossary, target_language),
                    },
                ],
            }
            last: Exception | None = None
            for attempt in range(provider.max_retries):
                try:
                    response = await provider._client.post(
                        f"{provider.base_url}/chat/completions", json=payload
                    )
                except Exception as exc:  # noqa: BLE001 - network error: worth a retry
                    last = exc
                    logger.warning("batch request attempt %d/%d failed: %s", attempt + 1, provider.max_retries, exc)
                    await asyncio.sleep(min(4.0, 0.5 * (2**attempt)))
                    continue
                if response.status_code >= 400:
                    body = response.text
                    logger.error("batch translate HTTP %s: %s", response.status_code, body[:300])
                    if is_quota_response(response.status_code, body):
                        low = body.lower()
                        raise QuotaLimitError(
                            f"HTTP {response.status_code} quota/rate limit: {body[:200]}",
                            retry_after=parse_retry_after(body, response.headers.get("retry-after")),
                            daily=any(marker in low for marker in _DAILY_MARKERS),
                        )
                    if response.status_code < 500:  # 400/401/403/404: retrying cannot help
                        raise RuntimeError(f"HTTP {response.status_code}: {body[:200]}")
                    last = RuntimeError(f"HTTP {response.status_code}: {body[:200]}")
                    await asyncio.sleep(min(4.0, 0.5 * (2**attempt)))
                    continue
                try:
                    text = _extract_chat_text(response.text)
                except ValueError as exc:
                    last = exc
                    logger.warning("batch response unreadable (attempt %d): %s", attempt + 1, exc)
                    await asyncio.sleep(min(4.0, 0.5 * (2**attempt)))
                    continue
                return parse_numbered_response(text, len(lines))
            raise RuntimeError(f"batch translation failed: {last}")

        async def chat_batch(lines, context, target_language):
            n = len(lines)
            result: dict[int, str] = {}
            pending = list(range(n))
            for round_no in range(3):  # first pass + up to two repair rounds
                sub = [lines[i] for i in pending]
                got = await request(sub, context, target_language)
                for local, index in enumerate(pending, 1):
                    new = got.get(local, "").strip()
                    if not new:
                        continue
                    old = result.get(index)
                    if old and needs_repair(lines[index], new, target_language):
                        continue  # repair did not help; keep what we had
                    result[index] = new
                pending = [i for i in range(n) if i not in result]
                if round_no == 0:  # one extra round for lines left untranslated
                    pending += [
                        i for i, t in result.items() if needs_repair(lines[i], t, target_language)
                    ]
                if not pending:
                    break
                logger.info("repairing %d of %d lines (round %d)", len(pending), n, round_no + 1)
            return [result.get(i, "") for i in range(n)]

        return chat_batch

    async def per_line(lines, context, target_language):
        return await translate_lines_individually(provider, lines, context, target_language)

    return per_line
