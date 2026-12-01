# Provider Guide

The application is provider-independent: `core/` only knows two interfaces,
and every concrete AI service lives behind them. You never hardcode a vendor.

```
core/transcription/base.py  →  class TranscriptionProvider(ABC)
    async transcribe(pcm, sample_rate=16000, language="en", is_final=True) -> str

core/translation/base.py    →  class TranslationProvider(ABC)
    async translate(text, context=[(src, tr), ...], is_final=True, target_language="fa") -> str
```

## Built-in providers

| Name | Kind | Where | Notes |
| --- | --- | --- | --- |
| `airouter` | transcription | `providers/transcription/airouter.py` | 9Router (`http://localhost:20128/v1`); WAV via OpenAI `input_audio` chat part or Whisper-style `/audio/transcriptions` (`AIROUTER_TRANSCRIPTION_MODE`) |
| `airouter` | translation | `providers/translation/airouter.py` | OpenAI-compatible `/chat/completions`; combo name as model gives automatic fallback |
| `custom` | transcription | `providers/transcription/custom.py` | POST base64 WAV → `{"text": "..."}` |
| `custom` | translation | `providers/translation/custom.py` | POST `{text, context, targetLanguage}` → `{"translation": "..."}` |

Model names are configuration, not code — change
them in `.env` (`TRANSCRIPTION_MODEL` / `TRANSLATION_MODEL`) as new models
are released. For `airouter`, the model is `AIROUTER_COMBO` (a combo name or
`provider/model` id); `AIROUTER_TRANSCRIPTION_MODEL` /
`AIROUTER_TRANSLATION_MODEL` override it per stage. The registry refuses
unknown names with a clear error.

## Adding a new provider (example: Whisper server)

1. **Implement the interface** — create `providers/transcription/whisper.py`:

```python
from core.transcription.base import TranscriptionProvider
from core.audio.utils import pcm_to_wav_bytes
import httpx

class WhisperTranscriptionProvider(TranscriptionProvider):
    name = "whisper"

    def __init__(self, endpoint: str) -> None:
        self.endpoint = endpoint
        self._client = httpx.AsyncClient(timeout=30)

    async def transcribe(self, pcm, sample_rate=16000, language="en", is_final=True) -> str:
        files = {"audio": ("chunk.wav", pcm_to_wav_bytes(pcm, sample_rate), "audio/wav")}
        response = await self._client.post(self.endpoint, files=files,
                                           data={"language": language})
        response.raise_for_status()
        return response.json()["text"].strip()
```

2. **Register it** — in `providers/registry.py`:

```python
TRANSCRIPTION_PROVIDERS = ("airouter", "whisper", "custom")
# inside build_transcription_provider():
if name == "whisper":
    from providers.transcription.whisper import WhisperTranscriptionProvider
    return WhisperTranscriptionProvider(endpoint=settings.whisper_url)
```

3. **Surface it (optional)** — add the option to the popup's Transcription
   Provider dropdown and to `/api/health`'s provider list.

4. **Test it** — mirror `tests/test_providers.py`: inject a stub client or
   `httpx.MockTransport`, assert prompt/payload shape and retry behaviour.

Requirements for any provider:

- Fully async; never block the event loop
- Retries with backoff for rate limits (see the 9Router implementations)
- Return `""` for audio with no speech (the pipeline then skips translation)
- `aclose()` releasing HTTP clients
- Never log or accept API keys from the client side — keys come from
  backend env/config only

## Provider switching

Switching providers is configuration: choose per session in the popup
(`transcriptionProvider` / `translationProvider` in the hello config) or set
server defaults in `.env`. The core pipeline, protocol and renderer do not
change. `tests/test_registry.py` verifies that both providers build and
switch without core involvement.

## Rate-limit notes (free provider tiers)

At 10 s windows (default) real-time playback issues roughly 6 requests per
minute for transcription + the same for translation — within the free tier,
but long videos with retries can still hit quota. Prefer paid keys or larger
`MAX_WINDOW_SECONDS` for heavy use, and let the built-in backoff handle
transient 429s.
