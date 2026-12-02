"""Caption-mode session: translate a video's captions ahead of playback.

No audio is captured. The extension sends the video id; the backend fetches
YouTube's timed captions, translates them in batches (starting at the
current playhead) and streams ordinary ``subtitle`` events whose
``startMs``/``endMs`` are the original caption times. The extension's
renderer then shows each one at the right moment of the video clock, so no
play/pause synchronisation logic is needed.
"""

from __future__ import annotations

import asyncio
import logging
import time

from core.subtitles.ordering import SubtitleOrdering
from core.transcript.cache import TranslationCache, cue_key
from core.transcript.cues import Cue, extract_video_id, merge_cues
from core.transcript.fetcher import TranscriptUnavailable, fetch_cues
from core.transcript.translator import BatchFn, TranscriptTranslator
from core.translation.base import TranslationProvider

logger = logging.getLogger(__name__)


class VideoSession:
    """Interface-compatible with Session/DemoSession for the WebSocket router."""

    is_caption_session = True

    def __init__(
        self,
        session_id: str,
        send,
        translation: TranslationProvider,
        batch_fn: BatchFn,
        source_language: str = "en",
        target_language: str = "fa",
        batch_size: int = 12,
        concurrency: int = 4,
        limiter=None,
        cache: TranslationCache | None = None,
        video_id: str | None = None,
        fetch=fetch_cues,
    ) -> None:
        self.id = session_id
        self._send = send
        self.translation = translation
        self.batch_fn = batch_fn
        self.source_language = source_language
        self.target_language = target_language
        self.batch_size = batch_size
        self.concurrency = concurrency
        self.limiter = limiter
        self.cache = cache
        self._initial_video_id = video_id
        self._fetch = fetch
        self.created_at = time.time()
        self.last_video_time_ms: float | None = None
        self.last_rate: float = 1.0
        self.closed = False
        self.video_id: str | None = None
        self.translator: TranscriptTranslator | None = None
        self._ordering = SubtitleOrdering()
        self._load_task: asyncio.Task | None = None

    # ------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        if self._initial_video_id:
            self.request_video(self._initial_video_id)

    def request_video(self, value: str) -> bool:
        """Load (or switch to) a video. Accepts an id or a YouTube URL."""
        video_id = extract_video_id(value)
        if not video_id:
            asyncio.ensure_future(
                self._send({"type": "status", "state": "error", "detail": "invalid-video-id"})
            )
            return False
        loading = self._load_task is not None and not self._load_task.done()
        if video_id == self.video_id and (loading or self.translator is not None):
            return True  # already loaded/loading; a failed load (translator None) may retry
        self._cancel_current()
        self.video_id = video_id
        self._ordering = SubtitleOrdering()
        self._load_task = asyncio.create_task(self._load(video_id), name=f"captions-{self.id}")
        return True

    def provide_cues(self, value: str, rows) -> bool:
        """Use caption rows fetched by the browser: ``[[startMs, endMs, text], ...]``."""
        video_id = extract_video_id(value)
        clean: list[tuple[float, float, str]] = []
        if isinstance(rows, list):
            for row in rows:
                try:
                    start, end, text = row
                    if not isinstance(text, str):
                        continue
                    clean.append((float(start), float(end), text))
                except (TypeError, ValueError):
                    continue
        cues = merge_cues(clean) if clean else []
        if not video_id or not cues:
            asyncio.ensure_future(
                self._send({"type": "status", "state": "error", "detail": "invalid-captions"})
            )
            return False
        loading = self._load_task is not None and not self._load_task.done()
        if video_id == self.video_id and (loading or self.translator is not None):
            return True
        self._cancel_current()
        self.video_id = video_id
        self._ordering = SubtitleOrdering()
        self._load_task = asyncio.create_task(
            self._load(video_id, cues=cues), name=f"captions-{self.id}"
        )
        return True

    def _cancel_current(self) -> None:
        if self._load_task and not self._load_task.done():
            self._load_task.cancel()
        if self.translator:
            asyncio.ensure_future(self.translator.close())
            self.translator = None

    # ----------------------------------------------------------------- load
    async def _status(self, state: str, detail: str = "") -> None:
        await self._send({"type": "status", "state": state, "detail": detail})

    async def _load(self, video_id: str, cues: list[Cue] | None = None) -> None:
        try:
            if cues is None:
                await self._status("loading-transcript", video_id)
                languages = list(dict.fromkeys([self.source_language, "en"]))
                try:
                    cues = await self._fetch(video_id, languages)
                except TranscriptUnavailable as exc:
                    logger.warning("video %s: no captions (%s)", video_id, exc)
                    await self._status("error", f"no-captions: {exc}")
                    return
            await self._status("translating", f"{len(cues)} cues")
            total = len(cues)
            done_count = 0
            translator_ref: list[TranscriptTranslator] = []
            await self._send({"type": "progress", "done": 0, "total": total})

            async def on_cue(cue: Cue, translated: str) -> None:
                event = self._ordering.make_event(
                    segment_id=f"cue-{video_id}-{cue.index}",
                    start_ms=cue.start_ms,
                    end_ms=cue.end_ms,
                    source=cue.text,
                    translated=translated,
                    is_final=True,
                    language=self.target_language,
                )
                if event is None:
                    return
                payload = event.to_dict()
                payload["live"] = False  # pre-timed: the renderer must not show it early/late
                await self._send(payload)
                nonlocal done_count
                done_count += 1
                if done_count % 5 == 0 or done_count == total:
                    await self._send({"type": "progress", "done": done_count, "total": total})
                if self.cache and done_count % 100 == 0 and translator_ref:
                    self._save_cache(cues, translator_ref[0])  # keep progress if we crash

            translator = TranscriptTranslator(
                cues=cues,
                batch_fn=self.batch_fn,
                provider=self.translation,
                on_cue=on_cue,
                target_language=self.target_language,
                batch_size=self.batch_size,
                concurrency=self.concurrency,
                limiter=self.limiter,
            )
            self.translator = translator
            translator_ref.append(translator)
            from_cache = 0
            if self.cache:
                known = self.cache.lookup(video_id, self.target_language)
                for cue in cues:
                    saved = known.get(cue_key(cue.start_ms, cue.text))
                    if saved:
                        translator.done[cue.index] = saved
                        await on_cue(cue, saved)
                        from_cache += 1
                if from_cache:
                    logger.info("video %s: %d/%d lines restored from cache", video_id, from_cache, total)
            translator.start(self.last_video_time_ms or 0.0)
            try:
                await translator.wait()
            finally:  # also runs when cancelled (tab closed): keep partial work
                self._save_cache(cues, translator)
            if translator.failed_batches:
                reason = translator.fatal_error or f"{translator.failed_batches} batches"
                await self._status("error", f"translation-failed: {reason}")
            else:
                note = f", {translator.missing} lines missing" if translator.missing else ""
                origin = " (from saved translation)" if from_cache == len(cues) else ""
                await self._status("subtitles-ready", f"{len(cues)} cues translated{note}{origin}")
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - never kill the websocket
            logger.exception("caption session %s failed", self.id)
            try:
                await self._status("error", "caption-session-failed")
            except Exception:  # noqa: BLE001
                pass

    def _save_cache(self, cues: list[Cue], translator: TranscriptTranslator) -> None:
        if not self.cache or not self.video_id:
            return
        rows = [
            (cue.start_ms, cue.end_ms, cue.text, translator.done[cue.index])
            for cue in cues
            if cue.index in translator.done
        ]
        self.cache.save(self.video_id, self.target_language, rows)

    # --------------------------------------------------------------- control
    def enqueue_audio(self, pcm: bytes, rate: float, video_time_ms: float | None) -> None:
        return None  # caption mode ignores audio

    def on_timing(self, video_time_ms: float, rate: float, playing: bool) -> None:
        self.last_video_time_ms = video_time_ms
        self.last_rate = rate or 1.0

    def on_seek(self, video_time_ms: float | None = None) -> None:
        if video_time_ms is not None:
            self.last_video_time_ms = video_time_ms
        if self.translator and not self.translator.complete:
            self.translator.reprioritize(self.last_video_time_ms or 0.0)

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self._load_task and not self._load_task.done():
            self._load_task.cancel()
            try:
                await self._load_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        if self.translator:
            await self.translator.close()
        await self.translation.aclose()
