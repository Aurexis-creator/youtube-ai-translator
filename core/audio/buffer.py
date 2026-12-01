"""A small rolling buffer for PCM16 mono audio.

The buffer keeps raw bytes plus the amount of audio (in *video* seconds,
i.e. real content seconds once playback speed is factored in) that each
byte range represents. It is the building block used by :class:`Segmenter`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

BYTES_PER_SAMPLE = 2  # PCM16 mono


@dataclass
class SpanEntry:
    """A piece of buffered audio: ``n`` seconds of content played at ``rate``."""

    content_seconds: float
    rate: float

    def video_seconds(self) -> float:
        """Seconds of *video* timeline covered by this span."""
        return self.content_seconds / max(self.rate, 0.01)


@dataclass
class RollingAudioBuffer:
    """Accumulates PCM16 mono chunks and tracks their video-time span."""

    sample_rate: int = 16000
    data: bytearray = field(default_factory=bytearray)
    spans: list[SpanEntry] = field(default_factory=list)

    def push(self, pcm: bytes, rate: float = 1.0) -> float:
        """Append a PCM chunk; returns the video seconds it covers."""
        if not pcm:
            return 0.0
        self.data.extend(pcm)
        seconds = len(pcm) / BYTES_PER_SAMPLE / self.sample_rate
        self.spans.append(SpanEntry(content_seconds=seconds, rate=rate))
        return seconds / max(rate, 0.01)

    def total_video_seconds(self) -> float:
        return sum(span.video_seconds() for span in self.spans)

    def total_audio_seconds(self) -> float:
        return sum(span.content_seconds for span in self.spans)

    def tail_bytes(self, video_seconds: float) -> bytes:
        """Return the last ``video_seconds`` of buffered audio as bytes."""
        if video_seconds <= 0:
            return b""
        # Walk spans backwards until we have enough video time.
        remaining = video_seconds
        take_samples = 0
        for span in reversed(self.spans):
            if remaining <= 0:
                break
            span_samples = span.content_seconds * self.sample_rate
            needed_samples = min(span_samples, remaining * max(span.rate, 0.01) * self.sample_rate)
            take_samples += int(needed_samples)
            remaining -= needed_samples / self.sample_rate / max(span.rate, 0.01)
        take_bytes = min(len(self.data), take_samples * BYTES_PER_SAMPLE)
        return bytes(self.data[-take_bytes:]) if take_bytes else b""

    def keep_tail(self, video_seconds: float) -> None:
        """Drop everything except the last ``video_seconds`` of audio."""
        tail = self.tail_bytes(video_seconds)
        self.data = bytearray(tail)
        # Approximate the retained span with the playback rate of the last span.
        last_rate = self.spans[-1].rate if self.spans else 1.0
        self.spans = [
            SpanEntry(content_seconds=len(tail) / BYTES_PER_SAMPLE / self.sample_rate, rate=last_rate)
        ]

    def clear(self) -> None:
        self.data = bytearray()
        self.spans = []

    def __len__(self) -> int:  # pragma: no cover - convenience
        return len(self.data)
