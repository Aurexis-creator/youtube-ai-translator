"""Shared fixtures and fakes for the test-suite."""

from __future__ import annotations

import math
import struct

import pytest

from core.audio.segmenter import AudioSegment
from core.transcription.base import TranscriptionProvider
from core.translation.base import TranslationProvider

SAMPLE_RATE = 16000


# ------------------------------------------------------------ PCM factories
def make_tone(seconds: float, freq: float = 440.0, amp: float = 0.4, rate: int = SAMPLE_RATE) -> bytes:
    """A sine burst clearly above the default silence threshold."""
    n = int(seconds * rate)
    out = bytearray()
    for i in range(n):
        value = amp * math.sin(2 * math.pi * freq * i / rate)
        out += struct.pack("<h", int(value * 32767))
    return bytes(out)


def make_silence(seconds: float, rate: int = SAMPLE_RATE) -> bytes:
    return bytes(int(seconds * rate) * 2)


# ------------------------------------------------------------------- fakes
class FakeTranscriptionProvider(TranscriptionProvider):
    """Deterministic transcription: 'English sentence <n>'."""

    name = "fake"

    def __init__(self, fail_times: int = 0, empty_prefixes: set[int] | None = None) -> None:
        self.calls = 0
        self.fail_times = fail_times
        self.empty_prefixes = empty_prefixes or set()

    async def transcribe(self, pcm, sample_rate=16000, language="en", is_final=True):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError("transcription boom")
        if self.calls in self.empty_prefixes:
            return "   "
        return f"English sentence {self.calls}"


class FakeTranslationProvider(TranslationProvider):
    """Deterministic translation: '[FA] <source>'."""

    name = "fake"

    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def translate(self, text, context=None, is_final=True, target_language="fa"):
        self.calls.append({"text": text, "context": list(context or []), "isFinal": is_final})
        return f"[FA] {text}"


# ---------------------------------------------------------------- fixtures
@pytest.fixture
def fake_transcription() -> FakeTranscriptionProvider:
    return FakeTranscriptionProvider()


@pytest.fixture
def fake_translation() -> FakeTranslationProvider:
    return FakeTranslationProvider()


@pytest.fixture
def make_segment():
    def _make(seq, is_final=True, start_ms=0.0, end_ms=4000.0, pcm=None):
        return AudioSegment(
            seq=seq,
            pcm=pcm or make_tone(1.0),
            sample_rate=SAMPLE_RATE,
            is_final=is_final,
            start_ms=start_ms,
            end_ms=end_ms,
            duration_ms=end_ms - start_ms,
        )

    return _make
