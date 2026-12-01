"""WebSocket protocol message helpers (client <-> backend)."""

from __future__ import annotations

import json
import struct

PROTOCOL_VERSION = 1


def encode_json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def decode_json(raw: str | bytes) -> dict:
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"invalid JSON frame: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("JSON frame must be an object")
    return data


def pcm_samples(pcm: bytes) -> int:
    """Number of PCM16 mono samples in a binary frame."""
    return len(pcm) // struct.calcsize("<h")


CLIENT_MESSAGE_TYPES = {"hello", "timing", "video-event", "load-video", "captions", "stop", "ping"}
SERVER_MESSAGE_TYPES = {"session", "status", "subtitle", "progress", "pong", "error"}


def validate_hello(config: dict | None) -> dict:
    """Whitelist the per-session config the client may override."""
    config = config or {}
    allowed = {
        "sourceLanguage": str,
        "targetLanguage": str,
        "transcriptionProvider": str,
        "translationProvider": str,
        "demo": bool,
        "demoInterval": (int, float),
        "demoCount": int,
        "mode": str,  # "audio" (live capture, default) or "captions"
        "videoId": str,
    }
    out: dict = {}
    for key, kind in allowed.items():
        if key in config:
            if isinstance(config[key], kind):
                out[key] = config[key]
    # Providers removed from the project (e.g. an old "gemini"/"openai" value
    # saved in the extension) fall back to the default, 9Router.
    for key in ("transcriptionProvider", "translationProvider"):
        if out.get(key) not in (None, "airouter", "custom"):
            del out[key]
    return out
