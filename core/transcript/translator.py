"""Translate a whole caption track, nearest-to-playhead first.

``TranscriptTranslator`` walks the cues in batches. It always starts with
the batch that contains the current video time and then moves forward, then
wraps around to the part before the playhead. When the viewer seeks,
``reprioritize`` restarts the walk from the new position, skipping cues
that are already translated.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable

from core.transcript.cues import Cue
from core.translation.base import TranslationProvider

logger = logging.getLogger(__name__)

FATAL_RE = re.compile(
    r"\b(401|403|404)\b|not[ _]found|no longer available|api key|permission|unauthorized|model is required",
    re.IGNORECASE,
)


class FatalTranslationError(Exception):
    """A permanent provider error (wrong model name, bad key): retrying cannot help."""


class QuotaLimitError(RuntimeError):
    """Rate limit / quota hit. ``retry_after`` (seconds) comes from the provider when known;
    ``daily`` means the allowance is used up for the day, so waiting a minute cannot help."""

    def __init__(self, message: str, retry_after: float | None = None, daily: bool = False) -> None:
        super().__init__(message)
        self.retry_after = retry_after
        self.daily = daily


def _is_fatal_error(exc: Exception) -> bool:
    return bool(FATAL_RE.search(str(exc)))


QUOTA_MARKERS = ("429", "503", "quota", "rate limit", "unavailable", "overloaded")


def _is_quota_error(exc: Exception) -> bool:
    """True for rate-limit / quota / provider-down errors (retrying later helps)."""
    text = str(exc).lower()
    return any(marker in text for marker in QUOTA_MARKERS)


# translate_batch(lines, context, target_language) -> translated lines
BatchFn = Callable[[list[str], list[tuple[str, str]], str], Awaitable[list[str]]]
# on_cue(cue, translated) -> None
CueSink = Callable[[Cue, str], Awaitable[None]]


async def translate_lines_individually(
    provider: TranslationProvider,
    lines: list[str],
    context: list[tuple[str, str]],
    target_language: str,
    concurrency: int = 4,
) -> list[str]:
    """Fallback used when batch translation is unavailable or malformed."""
    semaphore = asyncio.Semaphore(concurrency)

    async def one(text: str) -> str:
        async with semaphore:
            return await provider.translate(
                text, context=context, is_final=True, target_language=target_language
            )

    return list(await asyncio.gather(*(one(line) for line in lines)))


class TranscriptTranslator:
    def __init__(
        self,
        cues: list[Cue],
        batch_fn: BatchFn,
        provider: TranslationProvider,
        on_cue: CueSink,
        target_language: str = "fa",
        batch_size: int = 12,
        concurrency: int = 1,
        limiter: asyncio.Semaphore | None = None,
    ) -> None:
        self.cues = cues
        self.batch_fn = batch_fn
        self.provider = provider
        self.on_cue = on_cue
        self.target_language = target_language
        self.batch_size = max(1, batch_size)
        self.concurrency = max(1, concurrency)
        self._limiter = limiter  # shared across sessions (caps total in-flight requests)
        self._cooldown_until = 0.0
        self.done: dict[int, str] = {}
        self.failed_batches = 0
        self.missing = 0  # lines the model never returned, even after repair
        self.fatal_error: str | None = None
        # Seconds to wait before re-trying a batch that hit a quota/rate limit.
        self.quota_waits: tuple[float, ...] = (20.0, 45.0, 90.0)
        self._task: asyncio.Task | None = None
        self._finished = asyncio.Event()

    # ----------------------------------------------------------- ordering
    def _batches(self) -> list[list[Cue]]:
        return [self.cues[i : i + self.batch_size] for i in range(0, len(self.cues), self.batch_size)]

    def batch_order(self, video_time_ms: float) -> list[int]:
        """Batch indices: the one under the playhead, forward, then the earlier ones."""
        batches = self._batches()
        current = 0
        for i, batch in enumerate(batches):
            if batch[-1].end_ms >= video_time_ms:
                current = i
                break
        else:
            current = max(0, len(batches) - 1)
        return list(range(current, len(batches))) + list(range(0, current))

    def _context_before(self, batch: list[Cue]) -> list[tuple[str, str]]:
        ctx: list[tuple[str, str]] = []
        for i in range(max(0, batch[0].index - 4), batch[0].index):
            if i in self.done:
                ctx.append((self.cues[i].text, self.done[i]))
        return ctx

    # ---------------------------------------------------------------- run
    def start(self, video_time_ms: float = 0.0) -> None:
        self.reprioritize(video_time_ms)

    def reprioritize(self, video_time_ms: float) -> None:
        """(Re)start the walk from ``video_time_ms``; finished cues are kept."""
        if self._task and not self._task.done():
            self._task.cancel()
        self._finished.clear()
        self._task = asyncio.create_task(self._run(video_time_ms), name="transcript-translate")

    async def _run(self, video_time_ms: float) -> None:
        batches = self._batches()
        semaphore = self._limiter or asyncio.Semaphore(self.concurrency)
        local = asyncio.Semaphore(self.concurrency)

        async def one(index: int) -> None:
            async with local, semaphore:
                if self.fatal_error:
                    return
                delay = self._cooldown_until - asyncio.get_running_loop().time()
                if delay > 0:  # a quota hit paused every batch, not just the failing one
                    await asyncio.sleep(delay)
                batch = [c for c in batches[index] if c.index not in self.done]
                if batch:
                    await self._translate_batch(batch)

        # Tasks start in playhead-first order; at most ``concurrency`` run at once.
        tasks = [asyncio.create_task(one(i)) for i in self.batch_order(video_time_ms)]
        try:
            await asyncio.gather(*tasks)
            self._finished.set()
        except FatalTranslationError:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.failed_batches += 1
            logger.error("translation stopped: %s", self.fatal_error)
            self._finished.set()
        except asyncio.CancelledError:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

    async def _retry_after_quota(self, lines, context, hint: float | None = None) -> list[str] | None:
        """Wait out a quota window and retry the SAME batch (no request fan-out)."""
        for wait in self.quota_waits:
            if hint is not None:
                wait = min(max(wait, hint + 1.0), 180.0)
            self._cooldown_until = asyncio.get_running_loop().time() + wait
            logger.warning("quota/rate limit hit; retrying this batch in %.0fs", wait)
            await asyncio.sleep(wait)
            try:
                result = await self.batch_fn(lines, context, self.target_language)
                if len(result) == len(lines):
                    return result
                return None
            except Exception as exc:  # noqa: BLE001
                if not _is_quota_error(exc):
                    return None
                hint = getattr(exc, "retry_after", None)
                if getattr(exc, "daily", False):
                    self.fatal_error = f"daily quota used up: {str(exc)[:160]}"
                    raise FatalTranslationError(self.fatal_error) from exc
        return None

    async def _translate_batch(self, batch: list[Cue]) -> None:
        lines = [c.text for c in batch]
        context = self._context_before(batch)
        translated: list[str] | None = None
        try:
            translated = await self.batch_fn(lines, context, self.target_language)
            if len(translated) != len(lines):
                raise ValueError("batch length mismatch")
        except Exception as exc:  # noqa: BLE001 - provider errors vary widely
            translated = None
            if _is_fatal_error(exc):
                self.fatal_error = str(exc)[:200]
                raise FatalTranslationError(self.fatal_error) from exc
            if getattr(exc, "daily", False):
                self.fatal_error = f"daily quota used up: {str(exc)[:160]}"
                raise FatalTranslationError(self.fatal_error) from exc
            if _is_quota_error(exc):
                # Fanning out into one request per line would burn the quota
                # N times faster, so wait and retry the batch instead.
                translated = await self._retry_after_quota(
                    lines, context, getattr(exc, "retry_after", None)
                )
                if translated is None:
                    self.failed_batches += 1
                    logger.error("batch %d-%d skipped: quota still exhausted", batch[0].index, batch[-1].index)
                    return
            elif isinstance(exc, ValueError) and "length mismatch" in str(exc):
                logger.warning("batch translation failed (%s); translating line by line", exc)
                try:
                    translated = await translate_lines_individually(
                        self.provider, lines, context, self.target_language
                    )
                except Exception:  # noqa: BLE001
                    self.failed_batches += 1
                    logger.exception(
                        "line-by-line translation failed for cues %d-%d", batch[0].index, batch[-1].index
                    )
                    return
            else:
                # Unknown failure: one more try, never a per-line fan-out (that burns quota).
                logger.warning("batch translation failed (%s); retrying once", exc)
                await asyncio.sleep(2.0)
                try:
                    translated = await self.batch_fn(lines, context, self.target_language)
                    if len(translated) != len(lines):
                        raise ValueError("batch length mismatch")
                except Exception:  # noqa: BLE001
                    self.failed_batches += 1
                    logger.exception(
                        "batch %d-%d failed twice, skipped", batch[0].index, batch[-1].index
                    )
                    return
        for cue, text in zip(batch, translated, strict=True):
            text = (text or "").strip()
            if not text:
                self.missing += 1
                continue
            self.done[cue.index] = text
            await self.on_cue(cue, text)

    async def wait(self) -> None:
        """Wait until a walk has run through all batches (survives reprioritize)."""
        await self._finished.wait()

    @property
    def complete(self) -> bool:
        return len(self.done) >= len(self.cues)

    async def close(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
