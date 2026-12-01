"""PCM helpers shared by the core engine and providers."""

from __future__ import annotations

import io
import math
import struct
import wave

BYTES_PER_SAMPLE = 2


def rms(pcm: bytes) -> float:
    """Root-mean-square of a PCM16 chunk, normalized to [0, 1]."""
    n = len(pcm) // 2
    if n == 0:
        return 0.0
    samples = struct.unpack(f"<{n}h", pcm[: n * 2])
    acc = 0.0
    for s in samples:
        acc += float(s) * float(s)
    return math.sqrt(acc / n) / 32768.0


def pcm_duration_seconds(pcm: bytes, sample_rate: int = 16000) -> float:
    return len(pcm) / BYTES_PER_SAMPLE / sample_rate


def float_to_int16(samples: list[float] | bytes) -> bytes:
    """Convert float samples in [-1, 1] to little-endian PCM16 bytes."""
    out = bytearray()
    for s in samples:
        v = max(-1.0, min(1.0, s))
        out += struct.pack("<h", int(v * 32767))
    return bytes(out)


def pcm_to_wav_bytes(pcm: bytes, sample_rate: int = 16000, channels: int = 1) -> bytes:
    """Wrap raw PCM16 bytes in a WAV container (useful for custom providers)."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    return buf.getvalue()
