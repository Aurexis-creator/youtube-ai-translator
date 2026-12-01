"""Streaming audio segmenter.

Audio arrives as a continuous stream of PCM chunks that does **not** align
with sentence boundaries. The segmenter turns the stream into manageable
segments using two rules:

1. *Silence rule*: when a speech run is followed by at least
   ``silence_seconds`` of quiet audio and enough speech was buffered
   (``min_window_seconds``), the buffered audio is emitted as a **final**
   segment (a completed sentence or pause-delimited phrase).
2. *Window rule*: when ``max_window_seconds`` of video time has buffered
   without silence, the audio is emitted as a **provisional** segment
   (``is_final=False``) with a small overlap retained so the next final
   segment can cover the completion of that sentence.

The pipeline translates both kinds, and final segments may supersede the
provisional segment they extend. Timestamps are kept on the *video clock*
so the extension can render subtitles in sync with the player.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from core.audio.buffer import RollingAudioBuffer
from core.audio.utils import rms

_SAMPLE_RATE = 16000


@dataclass
class AudioSegment:
    """A segment of audio ready for transcription."""

    seq: int
    pcm: bytes
    sample_rate: int = _SAMPLE_RATE
    is_final: bool = True
    start_ms: float | None = None  # video clock
    end_ms: float | None = None  # video clock
    duration_ms: float = 0.0  # video-time duration

    @property
    def audio_seconds(self) -> float:
        return len(self.pcm) / 2 / self.sample_rate


@dataclass
class Segmenter:
    """Splits a live PCM stream into provisional/final segments."""

    sample_rate: int = _SAMPLE_RATE
    min_window_seconds: float = 1.0
    max_window_seconds: float = 10.0
    silence_seconds: float = 0.7
    silence_threshold: float = 0.006
    overlap_seconds: float = 1.0
    max_silence_drop_seconds: float = 30.0
    _buffer: RollingAudioBuffer = field(init=False)
    _silence_run: float = 0.0
    _speech_seen: bool = False
    _clock_ms: float = 0.0  # fallback video clock when no videoTime is provided
    _seq_counter: itertools.count = field(init=False)

    def __post_init__(self) -> None:
        self._buffer = RollingAudioBuffer(sample_rate=self.sample_rate)
        self._seq_counter = itertools.count()

    # ------------------------------------------------------------------ push
    def push(self, pcm: bytes, rate: float = 1.0, video_time_ms: float | None = None) -> list[AudioSegment]:
        """Feed one PCM chunk (PCM16 mono @ ``sample_rate``) and get new segments."""
        if not pcm:
            return []
        video_seconds = self._buffer.push(pcm, rate=rate)
        energy = rms(pcm)
        if energy < self.silence_threshold:
            self._silence_run += video_seconds
        else:
            self._silence_run = 0.0
            self._speech_seen = True

        if video_time_ms is not None:
            self._clock_ms = float(video_time_ms)
        else:
            self._clock_ms += video_seconds * 1000.0

        return self._maybe_emit()

    # ----------------------------------------------------------- finalize
    def _maybe_emit(self) -> list[AudioSegment]:
        segments: list[AudioSegment] = []
        buffered = self._buffer.total_video_seconds()

        # Pure silence for a long time: discard, it carries no content.
        if not self._speech_seen and buffered >= self.max_silence_drop_seconds:
            self._buffer.clear()
            self._silence_run = 0.0
            return segments

        # 1) Silence rule -> finalized segment.
        if (
            self._speech_seen
            and self._silence_run >= self.silence_seconds
            and buffered >= self.min_window_seconds
        ):
            segments.append(self._emit(is_final=True))
            return segments

        # 2) Window rule -> provisional segment with retained overlap.
        if buffered >= self.max_window_seconds:
            segments.append(self._emit(is_final=False))
        return segments

    def _emit(self, is_final: bool) -> AudioSegment:
        pcm = bytes(self._buffer.data)
        buffered = self._buffer.total_video_seconds()
        end_ms = self._clock_ms
        start_ms = end_ms - buffered * 1000.0
        segment = AudioSegment(
            seq=next(self._seq_counter),
            pcm=pcm,
            sample_rate=self.sample_rate,
            is_final=is_final,
            start_ms=round(start_ms, 1),
            end_ms=round(end_ms, 1),
            duration_ms=round(buffered * 1000.0, 1),
        )
        if is_final:
            self._buffer.clear()
            self._silence_run = 0.0
            self._speech_seen = False
        else:
            self._buffer.keep_tail(self.overlap_seconds)
        return segment

    # ------------------------------------------------------------- control
    def seek_reset(self) -> None:
        """Discard buffered audio after a seek; it will never be played again."""
        self._buffer.clear()
        self._silence_run = 0.0
        self._speech_seen = False

    @property
    def buffered_video_seconds(self) -> float:
        return self._buffer.total_video_seconds()
