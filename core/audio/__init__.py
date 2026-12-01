"""Audio utilities: rolling buffer, streaming segmenter and PCM helpers."""

from core.audio.buffer import RollingAudioBuffer
from core.audio.segmenter import AudioSegment, Segmenter
from core.audio.text_merge import trim_leading_overlap
from core.audio.utils import float_to_int16, pcm_duration_seconds, pcm_to_wav_bytes, rms

__all__ = [
    "AudioSegment",
    "RollingAudioBuffer",
    "Segmenter",
    "float_to_int16",
    "pcm_duration_seconds",
    "pcm_to_wav_bytes",
    "rms",
    "trim_leading_overlap",
]
