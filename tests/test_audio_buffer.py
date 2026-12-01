"""Tests for the rolling audio buffer."""

import pytest

from core.audio.buffer import RollingAudioBuffer
from tests.conftest import make_tone


def test_push_tracks_video_seconds_with_playback_rate():
    buf = RollingAudioBuffer(sample_rate=16000)
    covered = buf.push(make_tone(1.0), rate=1.0)
    assert covered == pytest.approx(1.0)
    covered = buf.push(make_tone(1.0), rate=2.0)
    assert covered == pytest.approx(0.5)
    assert buf.total_video_seconds() == pytest.approx(1.5)
    assert buf.total_audio_seconds() == pytest.approx(2.0)


def test_tail_bytes_returns_last_second():
    buf = RollingAudioBuffer(sample_rate=16000)
    buf.push(make_tone(3.0), rate=1.0)
    tail = buf.tail_bytes(1.0)
    assert len(tail) == 16000 * 2


def test_keep_tail_discards_old_audio():
    buf = RollingAudioBuffer(sample_rate=16000)
    buf.push(make_tone(3.0), rate=1.0)
    buf.keep_tail(1.0)
    assert buf.total_video_seconds() == pytest.approx(1.0)


def test_clear_resets_state():
    buf = RollingAudioBuffer(sample_rate=16000)
    buf.push(make_tone(2.0), rate=1.0)
    buf.clear()
    assert buf.total_video_seconds() == 0.0
    assert len(buf.data) == 0


def test_empty_push_is_ignored():
    buf = RollingAudioBuffer(sample_rate=16000)
    assert buf.push(b"", rate=1.0) == 0.0
