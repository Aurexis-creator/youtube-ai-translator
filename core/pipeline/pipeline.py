"""End-to-end translation pipeline.

Wires the segmenter, the transcription provider, the context manager and
the translation provider together:

    audio chunks -> Segmenter -> TranscriptionProvider -> TextMerge
        -> TranslationProvider (with rolling context) -> SubtitleEvent

Design invariants enforced here:

* every segment is processed exactly once (no duplicate translations),
* provisional segments are translated immediately for low latency and can
  later be superseded by the final segment that completes the sentence,
* overlap-duplicated leading words of final transcripts are trimmed,
* subtitle events are ordered by video start time.
"""

from __future__ import annotations

import asyncio
import logging
import time
import os
from collections.abc import Awaitable, Callable

from core.audio.segmenter import AudioSegment, Segmenter
from core.audio.text_merge import trim_leading_overlap
from core.context.manager import ContextManager
from core.subtitles.events import SessionStats
from core.subtitles.ordering import SubtitleOrdering
from core.transcription.base import TranscriptionProvider
from core.translation.base import TranslationProvider

logger = logging.getLogger(__name__)

Emitter = Callable[[dict], Awaitable[None]]


class TranslationPipeline:
    def __init__(
        self,
        transcription: TranscriptionProvider,
        translation: TranslationProvider,
        segmenter: Segmenter,
        context: ContextManager | None = None,
        ordering: SubtitleOrdering | None = None,
        emit: Emitter | None = None,
        source_language: str = "en",
        target_language: str = "fa",
        glossary: list[str] | None = None,
        stats: SessionStats | None = None,
        max_concurrency: int | None = None,
    ) -> None:
        self.transcription = transcription
        self.translation = translation
        self.segmenter = segmenter
        self.context = context or ContextManager()
        self.ordering = ordering or SubtitleOrdering()
        self.emit = emit or self._noop_emit
        self.source_language = source_language
        self.target_language = target_language
        self.glossary = glossary or []
        self.stats = stats or SessionStats()
        self._last_source_text: str = ""
        if max_concurrency is None:
            try:
                max_concurrency = int(os.environ.get("PIPELINE_CONCURRENCY", "1"))
            except ValueError:
                max_concurrency = 1
        self.max_concurrency = max(1, max_concurrency)
        self._sem = asyncio.Semaphore(self.max_concurrency)
        self._tasks: set[asyncio.Task] = set()

    @staticmethod
    async def _noop_emit(_event: dict) -> None:  # pragma: no cover
        return None

    # ------------------------------------------------------------ audio in
    async def handle_audio(self, pcm: bytes, rate: float = 1.0, video_time_ms: float | None = None) -> None:
        """Feed one audio chunk; emits subtitle events for any new segment."""
        self.stats.audio_frames += 1
        segments = self.segmenter.push(pcm, rate=rate, video_time_ms=video_time_ms)
        for segment in segments:
            if self.max_concurrency <= 1:
                await self.handle_segment(segment)
            else:
                # Process segments in parallel so slow AI calls never build a
                # backlog; subtitles are placed by video time, not arrival order.
                task = asyncio.create_task(self._guarded_segment(segment))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)

    async def _guarded_segment(self, segment: AudioSegment) -> None:
        async with self._sem:
            try:
                await self.handle_segment(segment)
            except Exception:  # noqa: BLE001 - one segment must not kill the session
                logger.exception("segment %s failed", segment.seq)

    # ------------------------------------------------------- segment flow
    async def handle_segment(self, segment: AudioSegment) -> None:
        """Transcribe + translate one segment and emit the subtitle event."""
        if self.context.is_seen(f"seg-{segment.seq}"):
            self.stats.skipped_duplicates += 1
            return

        t0 = time.perf_counter()
        try:
            text = await self.transcription.transcribe(
                segment.pcm,
                sample_rate=segment.sample_rate,
                language=self.source_language,
                is_final=segment.is_final,
            )
        except Exception:  # noqa: BLE001 - provider errors must not kill the session
            self.stats.errors += 1
            logger.exception("transcription failed for segment %s", segment.seq)
            await self.emit({"type": "status", "state": "error", "detail": "transcription-failed"})
            return

        text = self._clean_text(text)
        t1 = time.perf_counter()
        if not text:
            self.context.mark_processed(f"seg-{segment.seq}")
            return

        # Remove words duplicated by the retained audio overlap.
        text = trim_leading_overlap(self._last_source_text, text)

        try:
            translated = await self.translation.translate(
                text,
                context=[(e.source, e.translated) for e in self.context.build()],
                is_final=segment.is_final,
                target_language=self.target_language,
            )
        except Exception:  # noqa: BLE001
            self.stats.errors += 1
            logger.exception("translation failed for segment %s", segment.seq)
            await self.emit({"type": "status", "state": "error", "detail": "translation-failed"})
            return

        translated = self._clean_text(translated)
        t2 = time.perf_counter()
        logger.info(
            "seg %s: audio=%.1fs transcribe=%.1fs translate=%.1fs",
            segment.seq, segment.audio_seconds, t1 - t0, t2 - t1,
        )

        supersedes_id = None
        if segment.is_final:
            supersedes_id = self.context.consume_provisional()
            self.stats.segments_finalized += 1
        else:
            self.stats.segments_provisional += 1

        segment_id = f"seg-{segment.seq}"
        self.context.add(segment_id, text, translated, is_final=segment.is_final)
        self.context.mark_processed(segment_id)
        self._last_source_text = text

        event = self.ordering.make_event(
            segment_id=segment_id,
            start_ms=segment.start_ms,
            end_ms=segment.end_ms,
            source=text,
            translated=translated,
            is_final=segment.is_final,
            supersedes_id=supersedes_id,
            language=self.target_language,
        )
        if event is None:  # duplicate id guard
            self.stats.skipped_duplicates += 1
            return
        self.stats.translated += 1
        await self.emit(event.to_dict())

    # ------------------------------------------------------------- control
    def on_seek(self) -> None:
        """Discard buffered audio and pending provisional state after a seek."""
        self.segmenter.seek_reset()
        self.context.clear_provisional()
        self._last_source_text = ""

    async def aclose(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await self.transcription.aclose()
        await self.translation.aclose()

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _clean_text(text: str) -> str:
        if not text:
            return ""
        cleaned = text.strip()
        # Strip markdown fences / wrapping quotes some models add.
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("text"):
                cleaned = cleaned[4:]
        cleaned = cleaned.strip().strip('"').strip("'").strip()
        cleaned = " ".join(
            line.strip() for line in cleaned.splitlines() if line.strip()
        )
        return cleaned
