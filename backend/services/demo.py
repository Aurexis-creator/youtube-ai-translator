"""Demo pipeline: scripted Persian subtitles with no AI service and no API key.

This exists so the extension overlay (Phase 1) can be developed and
verified end-to-end before configuring any provider. When a session
connects with ``config.demo = true`` (or the backend runs with
``DEMO_MODE=true``), the server ignores audio and emits timed Persian
subtitle events at a steady pace.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import time

DEMO_SENTENCES: list[str] = [
    "سلام! در این ویدیو قرار است با معماری افزونه‌های مرورگر آشنا شویم.",
    "ابتدا با ساختار کلی پروژه و اجزای اصلی آن شروع می‌کنیم.",
    "این افزونه سه بخش دارد: رابط کاربری، ضبط صدای تب و بک‌اند پردازش.",
    "صدا با استفاده از رابط tabCapture دریافت و به‌صورت تکه‌های کوچک ارسال می‌شود.",
    "هر تکه‌ی صوتی به یک صف پردازش اضافه و به ترتیب تبدیل به متن می‌شود.",
    "سپس موتور ترجمه، جمله را با توجه به جمله‌های قبلی به فارسی روان برمی‌گرداند.",
    "زیرنویس‌ها با زمان‌بندی دقیق روی پخش‌کننده نمایش داده می‌شوند.",
    "در حالت واقعی، مدل پشت 9Router وظیفه‌ی تشخیص گفتار و ترجمه را بر عهده دارد.",
    "برای فعال‌سازی، کلید API خود را در فایل .env بک‌اند تنظیم کنید.",
    "حالت دمو برای آزمایش نمایش زیرنویس بدون نیاز به کلید API طراحی شده است.",
]

logger = logging.getLogger(__name__)


class DemoSession:
    """Emits scripted subtitle events; audio frames are ignored."""

    def __init__(self, session_id: str, send, interval: float = 3.0, count: int | None = None) -> None:
        self.id = session_id
        self._send = send
        self.interval = max(0.02, float(interval))
        self.count = count  # None = loop over all sentences once
        self._task: asyncio.Task | None = None
        self._clock_ms = 0.0
        self._seq = itertools.count()
        self.closed = False
        self.created_at = time.time()
        # Interface parity with Session: the router reads these when audio
        # frames arrive (they are simply ignored in demo mode).
        self.last_video_time_ms: float | None = None
        self.last_rate: float = 1.0

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name=f"demo-{self.id}")

    async def _run(self) -> None:
        sentences = DEMO_SENTENCES if self.count is None else DEMO_SENTENCES[: max(0, self.count)]
        duration_ms = self.interval * 1000 * 0.8
        try:
            for index, sentence in enumerate(sentences):
                if self.closed:
                    return
                await asyncio.sleep(self.interval)
                start_ms = self._clock_ms
                self._clock_ms += duration_ms
                event = {
                    "type": "subtitle",
                    "seq": next(self._seq),
                    "id": f"demo-{index}",
                    "startMs": round(start_ms, 1),
                    "endMs": round(start_ms + duration_ms, 1),
                    "source": "(demo mode — audio transcription disabled)",
                    "translated": sentence,
                    "isFinal": True,
                    "supersedesId": None,
                    "language": "fa",
                }
                await self._send(event)
            if not self.closed:
                await self._send(
                    {"type": "status", "state": "demo-complete", "detail": "all demo subtitles sent"}
                )
        except asyncio.CancelledError:  # pragma: no cover - normal shutdown
            pass
        except Exception:  # noqa: BLE001
            logger.exception("demo session %s crashed", self.id)

    def enqueue_audio(self, *_args) -> None:
        return None

    def on_timing(self, video_time_ms: float = 0.0, rate: float = 1.0, playing: bool = True) -> None:
        return None

    def on_seek(self) -> None:
        return None

    async def close(self) -> None:
        self.closed = True
        if self._task:
            self._task.cancel()
