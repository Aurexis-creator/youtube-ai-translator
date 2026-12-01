"""Tests for the streaming audio segmenter."""

import pytest

from core.audio.segmenter import Segmenter
from tests.conftest import make_silence, make_tone


def _segmenter(**overrides) -> Segmenter:
    defaults = dict(
        min_window_seconds=1.0,
        max_window_seconds=8.0,
        silence_seconds=0.7,
        silence_threshold=0.006,
        overlap_seconds=1.0,
    )
    defaults.update(overrides)
    return Segmenter(**defaults)


def test_silence_alone_emits_nothing():
    seg = _segmenter()
    assert seg.push(make_silence(5.0)) == []


def test_speech_followed_by_silence_emits_final_segment():
    seg = _segmenter()
    segments = seg.push(make_tone(2.0))
    assert segments == []
    segments = seg.push(make_silence(0.9))
    assert len(segments) == 1
    segment = segments[0]
    assert segment.is_final is True
    assert segment.duration_ms == pytest.approx(2900, rel=0.01)
    assert segment.start_ms == pytest.approx(0, abs=1)
    assert segment.end_ms == pytest.approx(2900, rel=0.01)


def test_long_speech_emits_provisional_with_overlap():
    seg = _segmenter()
    segments = seg.push(make_tone(8.1))
    assert len(segments) == 1
    provisional = segments[0]
    assert provisional.is_final is False
    # overlap retained for the next segment
    assert seg.buffered_video_seconds == pytest.approx(1.0, abs=0.05)


def test_final_after_provisional_covers_retained_overlap():
    seg = _segmenter(max_window_seconds=2.0)
    segments = seg.push(make_tone(2.1))
    assert segments[0].is_final is False
    segments = seg.push(make_silence(0.8))
    assert len(segments) == 1
    final = segments[0]
    assert final.is_final is True
    # retained ~1.0s + nothing new + 0.8s silence
    assert final.duration_ms > 1700


def test_seek_reset_discards_buffer():
    seg = _segmenter()
    seg.push(make_tone(3.0))
    assert seg.buffered_video_seconds > 0
    seg.seek_reset()
    assert seg.buffered_video_seconds == 0.0
    assert seg.push(make_silence(1.0)) == []


def test_video_time_ms_overrides_fallback_clock():
    seg = _segmenter()
    seg.push(make_tone(1.0), video_time_ms=100.0)
    segments = seg.push(make_silence(0.9), video_time_ms=1000.0)
    assert len(segments) == 1
    assert segments[0].end_ms == pytest.approx(1000.0)


def test_playback_rate_shortens_video_time():
    seg = _segmenter(max_window_seconds=1.0)
    # 4 s of audio at 2x speed = 2 s of video time -> exceeds max window
    segments = seg.push(make_tone(4.0), rate=2.0)
    assert len(segments) == 1
    assert segments[0].is_final is False
    assert segments[0].duration_ms == pytest.approx(2000, rel=0.01)


def test_sequence_numbers_are_monotonic():
    seg = _segmenter()
    seg.push(make_tone(2.0))
    first = seg.push(make_silence(0.9))[0]
    seg.push(make_tone(2.0))
    second = seg.push(make_silence(0.9))[0]
    assert second.seq == first.seq + 1
