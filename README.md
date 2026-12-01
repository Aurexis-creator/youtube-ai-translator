# YouTube AI Translator

Real-time, AI-powered Persian subtitles for YouTube videos — as an open-source Chrome extension plus a local Python backend.

The extension captures the audio of the YouTube tab **after you explicitly click Start**, streams it to a backend running on **your own machine**, transcribes the spoken English and translates it into natural Persian through your local 9Router, and renders the subtitles **directly inside the YouTube player**.

It does **not** depend on YouTube's existing captions or automatic captions: the transcription pipeline works on the video's actual audio.

![license](https://img.shields.io/badge/license-MIT-blue) ![python](https://img.shields.io/badge/python-3.10%2B-blue) ![chrome](https://img.shields.io/badge/chrome-manifest%20V3-orange)

---

## Features

- Near real-time English → Persian subtitles over the YouTube player
- Custom audio pipeline (tab capture → streaming chunks → transcription → translation) — independent from YouTube's caption system
- Modular, provider-independent architecture: transcription and translation are replaceable interfaces (9Router is the built-in provider; a custom HTTP provider is also supported)
- Contextual translation: a rolling window of previous sentences is sent to the model — technical terms stay consistent, never word-for-word
- Handles pause, resume, seeking forward/backward, playback speed changes, fullscreen and theater mode, and YouTube SPA navigation
- Provisional vs. finalized segments: long sentences start appearing before they are fully spoken and are replaced by the finalized version
- Duplicate prevention: overlap trimming + per-segment IDs guarantee no sentence is translated or shown twice
- Configurable subtitles: font size, position, Persian-only or bilingual display
- Demo mode: scripted Persian subtitles with **no API key**, for testing the overlay end-to-end
- Local-first: no account, no central server, no subscription. API keys stay in your local backend `.env`, never in the browser

## Repository layout

```
youtube-ai-translator/
├── extension/          Chrome extension (Manifest V3)
├── backend/            FastAPI app: WebSocket server, sessions, demo mode
├── core/               Provider-independent engine: audio, pipeline, context, subtitles
├── providers/          AI provider implementations (airouter, custom)
├── tests/              Pytest suite (73 tests: pipeline, protocol, websocket, providers...)
├── docs/               Architecture, wire protocol, provider guide, troubleshooting
├── .github/            CI workflow + issue templates
├── .env.example        Configuration template
└── requirements*.txt   Python dependencies
```

## Installation

### 1. Backend (Python 3.10+)

```bash
git clone https://github.com/<your-org>/youtube-ai-translator.git
cd youtube-ai-translator

python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                                  # Windows: copy .env.example .env
```

Edit `.env` and configure **9Router** (a local OpenAI-compatible router at `http://localhost:20128/v1`): create an API key in its dashboard, then:

```
AIROUTER_API_KEY=your_9router_key_here
AIROUTER_COMBO=your_combo_or_model_id
```

`AIROUTER_COMBO` accepts a combo name from the 9Router dashboard (models are tried in order with automatic fallback)  or a single model id as shown in the dashboard.

Start the backend:

```bash
uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

Verify it is alive: <http://127.0.0.1:8765/api/health>

> The backend listens on `127.0.0.1` only. It never needs to be exposed to the internet.

### 2. Chrome extension

1. Open `chrome://extensions`
2. Enable **Developer mode** (top right)
3. Click **Load unpacked** and select the `extension/` folder
4. Pin "YouTube AI Translator" to the toolbar

### 3. Use it

1. Open any YouTube video
2. Click the extension icon → **Start Translation**
3. Subtitles appear over the player a few seconds after speech starts
4. Click **Stop** to end the session

Tip: enable **Demo mode** in the popup (API Configuration section) to see scripted Persian subtitles without any API key or backend AI calls — useful to verify the overlay, sync and settings first.

## Configuration

All backend configuration lives in `.env` (see [`.env.example`](.env.example) for every variable):

| Variable | Default | Purpose |
| --- | --- | --- |
| `AIROUTER_BASE_URL` | `http://localhost:20128/v1` | 9Router OpenAI-compatible endpoint |
| `AIROUTER_API_KEY` | — | 9Router API key (created in the 9Router dashboard) |
| `AIROUTER_COMBO` | — | Combo name or model id used for transcription + translation |
| `AIROUTER_TRANSCRIPTION_MODEL` / `AIROUTER_TRANSLATION_MODEL` | — | Optional per-stage override of the combo |
| `AIROUTER_TRANSCRIPTION_MODE` | `chat` | `chat` (OpenAI `input_audio`) or `transcriptions` (Whisper-style endpoint) |
| `SOURCE_LANGUAGE` / `TARGET_LANGUAGE` | `en` / `fa` | Default languages; the popup can override per session |
| `MAX_WINDOW_SECONDS` | `10` | Max audio window before a provisional segment is emitted |
| `SILENCE_SECONDS` | `0.7` | Trailing silence that finalizes a sentence |
| `OVERLAP_SECONDS` | `1` | Audio overlap kept across provisional segments |
| `CONTEXT_WINDOW` | `6` | Previous sentences sent to the translator |
| `TRANSLATION_PROMPT` | built-in | Override the technical-translation system prompt |
| `GLOSSARY` | `Docker,Kubernetes,...` | Terms that must be translated consistently |
| `CUSTOM_TRANSLATION_URL` / `CUSTOM_TRANSCRIPTION_URL` | — | Plug in any HTTP service |

> **Note:** transcription sends real audio through the selected provider. With 9Router this only works when the model behind the combo accepts audio input ; text-only models will reject audio. In **Captions** mode (the default) no audio is sent at all: only text is translated, so any text model works.

Extension settings (backend URL, providers, subtitle size/position, bilingual display, demo mode) are stored in `chrome.storage.local` and editable in the popup.

## Architecture at a glance

```
YouTube tab
   │  (tab audio, after explicit user click)
   ▼
[Chrome extension]                      [Local backend — FastAPI]
 offscreen document                      /ws  (WebSocket)
 ├─ tabCapture stream id                 ├─ Session manager
 ├─ AudioWorklet → 16 kHz PCM chunks ──▶ ├─ Segmenter (silence + window rules)
 │                                        ├─ TranscriptionProvider  (9Router)
 │                                        ├─ Context manager (rolling window)
 │                                        ├─ TranslationProvider    (9Router)
 ◀── subtitle events (JSON) ────────────  └─ Ordering + duplicate guards
 │
 └─ content script: subtitle overlay
    inside the YouTube player (RTL)
```

Details in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), the wire protocol in [`docs/PROTOCOL.md`](docs/PROTOCOL.md).

## Testing

```bash
pip install -r requirements-dev.txt
pytest
```

The suite covers audio buffering/segmentation, overlap trimming, context management, subtitle ordering and duplicate prevention, timestamp handling, provider switching/retries, the WebSocket protocol and the demo pipeline — all with deterministic fakes, no network or API key needed.

Manual testing checklist (real videos): programming tutorials, cybersecurity content, fast speech, multiple speakers, long videos — see `docs/TROUBLESHOOTING.md`.

## Known limitations

- Latency is bounded by the segmenter window: short sentences appear within ~1–2 s after speech, long sentences are shown provisionally while still being spoken
- At extreme playback speeds (2x+) transcription accuracy can degrade; the audio is captured as played
- Audio captured while disconnected from the backend is buffered for ~10 s, then dropped
- Chrome only (Manifest V3 `tabCapture`); other browsers would need porting
- Persian rendering uses system fonts (Vazirmatn if installed, otherwise Tahoma); bundling a full Persian font is a possible improvement

## Privacy & security

- Audio leaves your computer **only** to the AI provider configured in your `.env` (9Router, i.e. whichever models you configured there) and only while a session is running
- API keys live exclusively in the backend `.env`; the extension never sees them, and they are never logged
- No telemetry, no accounts, no central servers
- See [`SECURITY.md`](SECURITY.md) and the permission explanations in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)

## Contributing

Contributions are welcome — new providers, latency improvements, better prompts, UI polish, tests. Start with [`CONTRIBUTING.md`](CONTRIBUTING.md) and the provider guide in [`docs/PROVIDERS.md`](docs/PROVIDERS.md).

## License

[MIT](LICENSE)

## Acknowledgements

- The Chrome Extensions samples project for the tabCapture + offscreen document pattern
