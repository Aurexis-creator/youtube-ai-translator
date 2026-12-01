"""Provider behaviour tests with injected stub clients / HTTP transports.

No real network or API key is used anywhere in this file.
"""

import asyncio
import base64
import json
from types import SimpleNamespace

import httpx
import pytest

from providers.transcription.airouter import AirRouterTranscriptionProvider
from providers.transcription.custom import CustomTranscriptionProvider
from providers.translation.airouter import AirRouterTranslationProvider
from providers.translation.custom import CustomTranslationProvider


# ------------------------------------------------- 9Router translation
def _chat_transport(body_json=None, body_text=None, status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["stream"] is False
        if body_text is not None:
            return httpx.Response(status, text=body_text)
        return httpx.Response(status, json=body_json)

    return httpx.MockTransport(handler)


def _router_provider(transport, **kwargs):
    return AirRouterTranslationProvider(
        base_url="http://localhost:20128/v1",
        api_key="kr-key",
        model="my-combo",
        client=httpx.AsyncClient(transport=transport),
        **kwargs,
    )


async def test_airouter_translation_returns_stripped_text():
    provider = _router_provider(_chat_transport({"choices": [{"message": {"content": "  پاسخ  "}}]}))
    result = await provider.translate("Hello", context=[("a", "الف")], is_final=True)
    assert result == "پاسخ"
    assert provider.system_prompt.startswith("You are a professional subtitle translator")
    await provider.aclose()


async def test_airouter_translation_accepts_sse_stream_body():
    sse = (
        'data: {"choices":[{"delta":{"content":"سل"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"ام"}}]}\n\n'
        "data: [DONE]\n"
    )
    provider = _router_provider(_chat_transport(body_text=sse))
    assert await provider.translate("Hello") == "سلام"
    await provider.aclose()


async def test_airouter_translation_fails_with_clear_error_on_http_error():
    from core.errors import ProviderError

    provider = _router_provider(_chat_transport(body_text="no providers", status=503), max_retries=1)
    with pytest.raises(ProviderError, match="9Router translation failed"):
        await provider.translate("Hello")
    await provider.aclose()


def test_extract_chat_text_handles_json_sse_empty_and_garbage():
    from providers.translation.airouter import _extract_chat_text

    assert _extract_chat_text('{"choices":[{"message":{"content":" hi "}}]}') == "hi"
    assert _extract_chat_text('{"choices":[{"message":{"content":[{"text":"a"},{"text":"b"}]}}]}') == "ab"
    assert _extract_chat_text('data: {"choices":[{"delta":{"content":"x"}}]}\ndata: [DONE]') == "x"
    with pytest.raises(ValueError):
        _extract_chat_text("")
    with pytest.raises(ValueError):
        _extract_chat_text("<html>nope</html>")


# ---------------------------------------------------------------- airouter
def _airouter_chat_transport():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["Authorization"] == "Bearer kr-key"
        payload = json.loads(request.content)
        assert payload["model"] == "my-combo"
        parts = payload["messages"][0]["content"]
        assert parts[0]["type"] == "text" and "verbatim" in parts[0]["text"]
        audio = parts[1]
        assert audio["type"] == "input_audio" and audio["input_audio"]["format"] == "wav"
        wav = base64.b64decode(audio["input_audio"]["data"])
        assert wav.startswith(b"RIFF")
        return httpx.Response(200, json={"choices": [{"message": {"content": " hello "}}]})

    return httpx.MockTransport(handler)


async def test_airouter_transcription_chat_mode_sends_input_audio():
    client = httpx.AsyncClient(transport=_airouter_chat_transport())
    provider = AirRouterTranscriptionProvider(
        base_url="http://localhost:20128/v1",
        api_key="kr-key",
        model="my-combo",
        mode="chat",
        client=client,
    )
    assert await provider.transcribe(b"\x00\x01" * 100, language="en") == "hello"
    await provider.aclose()


async def test_airouter_transcription_endpoint_mode_posts_wav():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/audio/transcriptions")
        content = request.content
        assert b"audio/wav" in content and b"RIFF" in content
        return httpx.Response(200, json={"text": " spoken words "})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = AirRouterTranscriptionProvider(
        base_url="http://localhost:20128/v1",
        api_key="kr-key",
        model="whisper-1",
        mode="transcriptions",
        client=client,
    )
    assert await provider.transcribe(b"\x00\x01" * 100) == "spoken words"
    await provider.aclose()


async def test_airouter_translation_uses_configured_endpoint_and_model():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["model"] == "my-combo"
        assert request.url.host == "localhost" and request.url.port == 20128
        return httpx.Response(200, json={"choices": [{"message": {"content": "ترجمه"}}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = AirRouterTranslationProvider(
        base_url="http://localhost:20128/v1",
        api_key="kr-key",
        model="my-combo",
        client=client,
    )
    assert provider.name == "airouter"
    assert await provider.translate("Hello", context=[], is_final=True) == "ترجمه"
    await provider.aclose()


# ------------------------------------------------------------------ custom
async def test_custom_transcription_posts_wav_and_reads_text():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        wav = base64.b64decode(payload["audio"])
        assert wav.startswith(b"RIFF")
        return httpx.Response(200, json={"text": " hello world "})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CustomTranscriptionProvider(endpoint="http://x/stt", client=client)
    assert await provider.transcribe(b"\x00\x01" * 100) == "hello world"
    await provider.aclose()


async def test_custom_translation_roundtrip():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["targetLanguage"] == "fa"
        return httpx.Response(200, json={"translation": "ترجمهٔ سفارشی"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CustomTranslationProvider(endpoint="http://x/tr", client=client)
    assert await provider.translate("hi", context=[], is_final=True) == "ترجمهٔ سفارشی"
    await provider.aclose()
