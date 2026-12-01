"""WebSocket protocol helpers."""

import pytest

from backend.websocket.protocol import decode_json, encode_json, pcm_samples, validate_hello


def test_json_roundtrip_preserves_persian():
    payload = {"type": "subtitle", "translated": "سلام دنیا"}
    encoded = encode_json(payload)
    assert "سلام دنیا" in encoded  # ensure_ascii=False keeps text readable
    assert decode_json(encoded) == payload


def test_decode_json_rejects_garbage():
    with pytest.raises(ValueError):
        decode_json("not json")
    with pytest.raises(ValueError):
        decode_json("[1, 2, 3]")


def test_pcm_samples_counts_samples():
    assert pcm_samples(b"\x00" * 100) == 50
    assert pcm_samples(b"") == 0


def test_validate_hello_whitelists_known_keys():
    config = {
        "sourceLanguage": "en",
        "targetLanguage": "fa",
        "demo": True,
        "demoInterval": 0.05,
        "demoCount": 3,
        "evil": "drop me",
        "transcriptionProvider": 123,  # wrong type -> dropped
    }
    out = validate_hello(config)
    assert out == {
        "sourceLanguage": "en",
        "targetLanguage": "fa",
        "demo": True,
        "demoInterval": 0.05,
        "demoCount": 3,
    }


def test_validate_hello_empty():
    assert validate_hello(None) == {}
    assert validate_hello("nonsense") == {}


def test_validate_hello_drops_removed_providers():
    from backend.websocket.protocol import validate_hello

    out = validate_hello({"translationProvider": "gemini", "transcriptionProvider": "openai", "mode": "captions"})
    assert "translationProvider" not in out and "transcriptionProvider" not in out
    assert out["mode"] == "captions"
    kept = validate_hello({"translationProvider": "airouter", "transcriptionProvider": "custom"})
    assert kept == {"translationProvider": "airouter", "transcriptionProvider": "custom"}
