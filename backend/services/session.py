"""Session: one WebSocket connection's translation pipeline + worker task."""

from __future__ import annotations

import asyncio
import logging
import time

from core.pipeline.pipeline import TranslationPipeline

logger = logging.getLogger(__name__)


class Session:
    """Owns the pipeline of a single connected client."""

    def __init__(self, session_id: str, pipeline: TranslationPipeline, send) -> None:
        self.id = session_id
        self.pipeline = pipeline
        self._send = send
        self._send_lock = asyncio.Lock()
        self.audio_queue: asyncio.Queue[tuple[bytes, float, float | None] | None] = asyncio.Queue()
        self.worker_task: asyncio.Task | None = None
        self.created_at = time.time()
        self.last_video_time_ms: float | None = None
        self.last_rate: float = 1.0
        self.closed = False

    # ---------------------------------------------------------------- I/O
    async def send(self, payload: dict) -> None:
        async with self._send_lock:
            await self._send(payload)

    def enqueue_audio(self, pcm: bytes, rate: float, video_time_ms: float | None) -> None:
        if not self.closed:
            self.audio_queue.put_nowait((pcm, rate, video_time_ms))

    async def start(self) -> None:
        self.worker_task = asyncio.create_task(self._run_worker(), name=f"worker-{self.id}")

    async def _run_worker(self) -> None:
        while True:
            item = await self.audio_queue.get()
            if item is None:
                break
            pcm, rate, video_time_ms = item
            backlog = self.audio_queue.qsize()
            if backlog > 25:
                logger.warning("audio backlog: %d frames (~%.0fs behind)", backlog, backlog * 0.2)
            self.last_video_time_ms = video_time_ms if video_time_ms is not None else self.last_video_time_ms
            self.last_rate = rate or self.last_rate
            try:
                await self.pipeline.handle_audio(pcm, rate=rate, video_time_ms=video_time_ms)
            except Exception:  # noqa: BLE001 - never let one frame kill the worker
                logger.exception("pipeline error in session %s", self.id)

    # ------------------------------------------------------------ control
    def on_timing(self, video_time_ms: float, rate: float, playing: bool) -> None:
        self.last_video_time_ms = video_time_ms
        self.last_rate = rate or 1.0
        if not playing and hasattr(self.pipeline.segmenter, "seek_reset"):
            # Paused: nothing new will arrive; keep the partial buffer warm.
            pass

    def on_seek(self) -> None:
        logger.info("session %s: seek detected, resetting pipeline buffers", self.id)
        self.pipeline.on_seek()

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.audio_queue.put_nowait(None)
        if self.worker_task:
            try:
                await asyncio.wait_for(self.worker_task, timeout=5.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self.worker_task.cancel()
        await self.pipeline.aclose()
