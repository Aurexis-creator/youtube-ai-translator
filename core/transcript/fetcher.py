"""Fetch a YouTube video's captions with ``youtube-transcript-api``.

The library is imported lazily so the rest of the backend (and its tests)
work without it. Fetching is blocking network I/O, so it runs in a worker
thread. Manually created captions are preferred over auto-generated ones.
"""

from __future__ import annotations

import asyncio
import logging

from core.errors import ProviderError
from core.transcript.cues import Cue, merge_cues

logger = logging.getLogger(__name__)


class TranscriptUnavailable(ProviderError):
    """The video has no usable captions (or they could not be fetched)."""


def _fetch_blocking(video_id: str, languages: list[str]) -> list[tuple[float, float, str]]:
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError as exc:
        raise TranscriptUnavailable(
            "package 'youtube-transcript-api' is not installed "
            "(run: pip install youtube-transcript-api)"
        ) from exc

    try:
        api = YouTubeTranscriptApi()
        transcript_list = api.list(video_id)
        try:
            # find_transcript prefers manually created captions over generated.
            transcript = transcript_list.find_transcript(languages)
        except Exception:  # noqa: BLE001 - no match in preferred languages
            transcript = next(iter(transcript_list))
        fetched = transcript.fetch()
        snippets = fetched.snippets if hasattr(fetched, "snippets") else fetched
        rows: list[tuple[float, float, str]] = []
        for item in snippets:
            if isinstance(item, dict):
                start, duration, text = item["start"], item.get("duration", 0.0), item["text"]
            else:
                start, duration, text = item.start, getattr(item, "duration", 0.0), item.text
            rows.append((start * 1000.0, (start + duration) * 1000.0, text))
        return rows
    except TranscriptUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - library raises many specific types
        raise TranscriptUnavailable(f"{type(exc).__name__}: {str(exc)[:200]}") from exc


async def fetch_cues(video_id: str, languages: list[str] | None = None) -> list[Cue]:
    """Return merged caption cues for ``video_id`` (raises TranscriptUnavailable)."""
    langs = languages or ["en"]
    rows = await asyncio.to_thread(_fetch_blocking, video_id, langs)
    cues = merge_cues(rows)
    if not cues:
        raise TranscriptUnavailable("video has empty captions")
    logger.info("video %s: %d caption lines -> %d cues", video_id, len(rows), len(cues))
    return cues
