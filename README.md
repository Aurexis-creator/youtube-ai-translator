# YouTube AI Translator

Persian subtitles for YouTube videos, produced by an AI model — a Chrome extension plus a small Python backend that runs on **your own machine**.

**How it works (default "Captions" mode):**

1. You open a YouTube video and click **Start Translation**.
2. The extension reads the video's captions from inside the YouTube page itself (so it works even where a server would be blocked by YouTube).
3. The local backend translates the whole transcript, in batches, with an AI model of your choice.
4. Subtitles are drawn inside the YouTube player, synced to the video clock. Optionally the video waits until the translation is finished (with progress and an ETA), then starts playing.

It works with **any OpenAI-compatible API**: Google AI Studio (Gemini), Groq, OpenRouter, a local 9Router, and so on. You bring your own key.

![license](https://img.shields.io/badge/license-MIT-blue) ![python](https://img.shields.io/badge/python-3.10%2B-blue) ![chrome](https://img.shields.io/badge/chrome-manifest%20V3-orange)

---

## Features

- Whole-video translation of YouTube captions, with live progress and ETA
- Option to wait for the full translation, then auto-play
- Translation starts at the current playhead, so seeking ahead still works
- Numbered-line batches: a dropped or merged line is detected and only that line is re-requested
- Quota-aware: on a rate limit (429) the backend waits as long as the provider says instead of retrying blindly; a used-up daily quota stops with a clear message
- Persian-only or bilingual subtitles; font size and position settings
- Demo mode: scripted subtitles with no API key, to test the overlay
- Optional live-audio mode (tab audio → transcription → translation) for videos without captions; it needs a model that accepts audio
- Local-first: no account, no central server. Your API key stays in the backend `.env`, never in the browser

## Repository layout

```
youtube-ai-translator/
├── extension/          Chrome extension (Manifest V3)
├── backend/            FastAPI app: WebSocket server, sessions, demo mode
├── core/               Engine: caption batching, translator, audio pipeline
├── providers/          AI providers (OpenAI-compatible "airouter", custom HTTP)
├── tests/              Pytest suite
├── docs/               Architecture, wire protocol, provider guide, troubleshooting
├── .env.example        Configuration template (start here)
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

### 2. Choose an AI model and edit `.env`

Open `.env` and fill in **three lines**. The variable names start with `AIROUTER_` for historical reasons; they work with any OpenAI-compatible service.

```dotenv
AIROUTER_BASE_URL=<API address of your provider>
AIROUTER_API_KEY=<your API key>
AIROUTER_COMBO=<model name>
```

| Provider | `AIROUTER_BASE_URL` | `AIROUTER_API_KEY` | `AIROUTER_COMBO` (model name) |
| --- | --- | --- | --- |
| Google AI Studio (Gemini) | `https://generativelanguage.googleapis.com/v1beta/openai` | key from <https://aistudio.google.com> | exact model id from AI Studio → *Get code* (`model="..."`) |
| Groq | `https://api.groq.com/openai/v1` | key from the Groq console | model id from Groq's model list |
| OpenRouter | `https://openrouter.ai/api/v1` | key from OpenRouter | model id (free ones end in `:free`) |
| 9Router (local) | `http://localhost:20128/v1` | dashboard → API Keys | combo name or `provider/model` |

Notes:

- **Do not guess the model name.** Copy it exactly from the provider; a wrong name gives `404 model not found`. Model names change over time.
- Free tiers have small quotas. Gemini on the free tier worked in testing with this project; the other rows use the standard OpenAI-compatible addresses but were not tried here. Check each provider's current limits yourself.
- Never paste your key into a chat, an issue or a screenshot. If you did, revoke it and create a new one.

### 3. Start the backend

```bash
uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

Check the first log line: it prints the API address that is really in use. Health check: <http://127.0.0.1:8765/api/health>

> The backend listens on `127.0.0.1` only. It never needs to be exposed to the internet.

### 4. Chrome extension

1. Open `chrome://extensions`
2. Enable **Developer mode** (top right)
3. Click **Load unpacked** and select the `extension/` folder
4. Pin "YouTube AI Translator" to the toolbar
5. After updating the files later, click **Reload** on the extension and refresh the YouTube tab

### 5. Use it

1. Open a YouTube video (one tab is enough)
2. Click the extension icon → keep the mode on **Captions** → **Start Translation**
3. A progress bar shows how much is translated. With "wait for full translation" enabled, the video starts by itself when done
4. Click **Stop** to end

Tip: enable **Demo mode** in the popup to test the overlay without any key.

## Saved translations and `.srt` download

Every finished translation is saved on your computer (the `cache/` folder next to the backend, one JSON file per video and language). Reopening the same video shows the subtitles instantly with no new API request, even after closing the tab; an interrupted translation resumes where it stopped.

In the popup, open **Saved subtitles (.srt)** to:

- download the Persian `.srt` (UTF-8) for any video player (VLC, MPC-HC, PotPlayer, ...). Name it like your video file so the player loads it automatically;
- download a bilingual (English + Persian) `.srt`;
- delete the saved translation, so the next Start translates that video again (for example after switching to a better model).

Turn this off with `CACHE_ENABLED=false`; change the folder with `CACHE_DIR`. Timings come from the YouTube video, so the `.srt` matches a downloaded copy of the same video; a trimmed or different cut may need a manual offset in the player.

## Configuration

Everything lives in `.env`; [`.env.example`](.env.example) documents every variable. The ones you will actually touch:

| Variable | Default | Purpose |
| --- | --- | --- |
| `AIROUTER_BASE_URL` | Gemini endpoint in the template | OpenAI-compatible API address |
| `AIROUTER_API_KEY` | — | Your API key |
| `AIROUTER_COMBO` | — | Model name used for translation |
| `AIROUTER_TRANSLATION_MODEL` | — | Optional: a different model just for translation |
| `TRANSCRIPT_BATCH_SIZE` | `12` (template: `30`) | Subtitle lines per request. Bigger = fewer requests |
| `TRANSCRIPT_CONCURRENCY` | `4` (template: `2`) | Requests in flight at once. Lower it to `1` if you see 429 |
| `CACHE_ENABLED` / `CACHE_DIR` | `true` / `cache` | Save finished translations on disk (and allow `.srt` download) |
| `PROVIDER_MAX_RETRIES` | `3` | Retries for network/server errors (not for 429) |
| `GLOSSARY` | `Docker,Kubernetes,...` | Terms kept consistent / untranslated |
| `SOURCE_LANGUAGE` / `TARGET_LANGUAGE` | `en` / `fa` | Default languages (the popup can override) |
| `CUSTOM_TRANSLATION_URL` / `CUSTOM_TRANSCRIPTION_URL` | — | Plug in your own HTTP service |

The `MAX_WINDOW_SECONDS`, `SILENCE_SECONDS`, `OVERLAP_SECONDS`, `CONTEXT_WINDOW` and related settings only matter for the optional live-audio mode.

Extension settings (backend URL, mode, wait-for-full, subtitle size/position, bilingual display, demo mode) are stored in `chrome.storage.local` and edited in the popup.

## Troubleshooting (most common)

| Symptom | Likely cause and fix |
| --- | --- |
| Startup log shows an address you did not put in `.env` | A variable set in the terminal or Windows overrides `.env`. Clear it: `Remove-Item Env:AIROUTER_BASE_URL, Env:AIROUTER_API_KEY, Env:AIROUTER_COMBO` (PowerShell) and restart |
| `404` / `model not found` | Wrong model name. Copy the exact id from the provider |
| `401` / `403` | Wrong or revoked key |
| `429 Too Many Requests` / "quota exceeded" | Rate limit of the free tier. Set `TRANSCRIPT_CONCURRENCY=1`; the backend already waits as long as the provider asks. If the message says "daily", the quota is used up for today |
| Stuck on "Connecting…" | The backend is not running, or the popup's backend URL is wrong. Check the health URL above |
| Translation finished but no subtitles | Reload the extension, refresh the YouTube tab and start again |
| A line stays in English / the log shows `repairing N of M lines` | Normal: the model skipped a line and only that line is re-requested |
| `no-captions` | The video has no captions, or the page could not read them. Try another video, or use the live-audio mode with an audio-capable model |

More in [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

## Architecture at a glance

```
YouTube tab
 └─ content script ── reads captions from the page ──┐
                                                      ▼
[Chrome extension] ◀── subtitle events ──── [Local backend — FastAPI, /ws]
 ├─ popup / background / offscreen            ├─ caption batching (numbered lines)
 └─ overlay inside the YouTube player         ├─ translator: parallel batches, repair, quota waits
                                              └─ OpenAI-compatible API (your key, your model)
```

Details in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md); the wire protocol in [`docs/PROTOCOL.md`](docs/PROTOCOL.md). (Parts of the architecture document describe the live-audio mode.)

## Testing

```bash
pip install -r requirements-dev.txt
pytest
```

The tests use deterministic fakes: no network and no API key are needed.

## Known limitations

- Quality depends on the model you choose; free models are less fluent and may skip or merge lines (the repair step handles most of it)
- Free API tiers have request and daily limits; a long video can exhaust them
- Captions mode needs the video to have captions (manual or automatic). The live-audio mode needs a model that accepts audio and is less polished
- The in-page caption reading relies on YouTube's internal endpoints, which can change
- Chrome only (Manifest V3)
- Persian rendering uses system fonts (Vazirmatn if installed, otherwise Tahoma)

## Privacy & security

- Caption text (and, in live-audio mode, audio) is sent **only** to the API address you configured in `.env`
- API keys live only in the backend `.env`; the extension never sees them and they are never logged
- No telemetry, no accounts, no central servers
- See [`SECURITY.md`](SECURITY.md) and the permission notes in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)

## Contributing

Contributions are welcome — providers, prompts, quality and latency improvements, UI polish, tests. Start with [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`docs/PROVIDERS.md`](docs/PROVIDERS.md).

## License

[MIT](LICENSE)

## Acknowledgements

- The Chrome Extensions samples project for the tabCapture + offscreen document pattern
