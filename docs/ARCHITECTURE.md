# Architecture

This document explains how the pieces fit together, why the design looks the
way it does, and which browser permissions are used and why.

## Components

### 1. Chrome extension (`extension/`, Manifest V3)

| File | Role |
| --- | --- |
| `manifest.json` | MV3 manifest: permissions, content scripts, action popup |
| `background.js` | Service worker: orchestrates start/stop, creates/closes the offscreen document, relays messages, owns the toolbar badge |
| `popup.html` / `popup.js` / `styles.css` | UI: Start/Stop, languages, providers, backend URL, subtitle settings, connection status, demo mode |
| `offscreen.html` / `offscreen.js` | Offscreen document: owns tab-audio capture **and** the WebSocket client (auto-reconnect, exponential backoff, 10 s audio ring buffer) |
| `audio-capture.js` | Consumes the tabCapture stream: `getUserMedia(chromeMediaSource: 'tab')` → AudioWorklet → resample to 16 kHz mono PCM16 → ~200 ms frames |
| `audio-worklet.js` | AudioWorklet processor collecting Float32 samples off the main thread |
| `content.js` | Content script: mounts the overlay, reads `video.currentTime`, reports timing/seek/rate events, forwards subtitle events to the renderer |
| `subtitle-renderer.js` | Overlay renderer: maps video-clock timestamps to visible subtitles |
| `subtitle.css` | Overlay styles (RTL, semi-transparent, configurable size/position) |

### 2. Backend (`backend/`, FastAPI + AsyncIO)

| Module | Role |
| --- | --- |
| `main.py` | App factory, CORS, startup wiring. Run with `uvicorn backend.main:app` |
| `config.py` | Settings from env / `.env` (keys never leave the backend) |
| `websocket/router.py` | `/ws` endpoint: handshake, binary audio frames, control messages |
| `websocket/protocol.py` | Message schema helpers + hello-config whitelist |
| `services/manager.py` | Session creation via the provider registry |
| `services/session.py` | Per-session worker queue: audio → pipeline (sequential ⇒ ordering guaranteed) |
| `services/demo.py` | Demo session: scripted Persian subtitles, no AI, no key |
| `api/routes.py` | `/api/health`, `/api/sessions` |

### 3. Core engine (`core/`, provider-independent)

```
audio chunks ─▶ Segmenter ─▶ TranscriptionProvider ─▶ trim_leading_overlap
                    │                                        │
                    │                              TranslationProvider
                    │                              (with ContextManager)
                    ▼                                        ▼
             AudioSegment(seq, is_final,            SubtitleOrdering → SubtitleEvent
             start_ms/end_ms on video clock)        (seq, id, startMs, endMs,
                                                     isFinal, supersedesId)
```

- **`core/audio/segmenter.py`** — turns the raw stream into segments. Two rules: trailing silence ≥ `SILENCE_SECONDS` finalizes a segment; buffering ≥ `MAX_WINDOW_SECONDS` emits a *provisional* segment and keeps a small overlap so the next final segment completes the sentence. Audio beyond a long pure-silence stretch is dropped. Segments carry their span on the **video clock**, computed from per-frame playback rate, so playback speed changes keep subtitles aligned.
- **`core/context/manager.py`** — bounded rolling window (default 6) of previous `(source, translation)` pairs, duplicate-segment guard, and provisional→final supersession bookkeeping. The full transcript is never re-sent to the model.
- **`core/subtitles/`** — event model and ordering gatekeeper (monotonic `seq`, one event per segment id, sorted by start time).
- **`core/pipeline/pipeline.py`** — glues everything together; provider failures emit a status event instead of killing the session; `on_seek()` discards buffered audio that will never be played.
- **`core/translation/prompts.py`** — configurable system prompt optimized for technical/educational content + the user-message builder (context block, fragment note, glossary).

### 4. Providers (`providers/`)

Registered in `providers/registry.py`; the core only knows the ABCs in
`core/transcription/base.py` / `core/translation/base.py`. Implemented:

- `airouter` transcription — 9Router (`http://localhost:20128/v1`); PCM16 wrapped in WAV, sent as OpenAI `input_audio` chat part (`AIROUTER_TRANSCRIPTION_MODE=chat`) or multipart `POST /audio/transcriptions` (`transcriptions`); retries with backoff
- `airouter` translation — OpenAI-compatible `/chat/completions`; `AIROUTER_COMBO` (combo name or `provider/model` id) as the model, so the router's automatic fallback applies
- `custom` (both kinds) — tiny HTTP JSON contract, base64 WAV in / `{"text"}` out for transcription; `{"text","context","targetLanguage"}` in / `{"translation"}` out for translation

Adding a provider = implement one ABC + one registry entry. No core changes.
See [`PROVIDERS.md`](PROVIDERS.md).

## Real-time flow

1. User clicks **Start Translation** in the popup (the click is the user
   gesture required by `chrome.tabCapture`).
2. The popup obtains a stream id via `chrome.tabCapture.getMediaStreamId`,
   then messages the background worker, which ensures the offscreen document
   exists (`chrome.offscreen`, reason `AUDIO_PLAYBACK`) and forwards the id.
3. The offscreen document calls `getUserMedia({audio: {mandatory:
   {chromeMediaSource: 'tab', chromeMediaSourceId: <id>}}})`.
   Tab capture silences the tab, so the captured stream is also connected to
   `AudioContext.destination` to keep the original audio audible.
4. Audio frames (~200 ms, 16 kHz PCM16 mono) flow over the WebSocket as
   **binary** frames; the content script reports the video clock (`timing`
   messages ~4 Hz) so every segment gets video-clock timestamps.
5. Backend: segmenter → transcription → translation (sequential per session)
   → subtitle events as JSON text frames.
6. Content script renders events over the player; every 200 ms it picks the
   segment whose `[startMs-150, endMs+600]` window contains the current video
   time (preferring finalized entries).

## Playback edge cases

| Event | Handling |
| --- | --- |
| Pause | Tab audio goes silent; session stays alive; timing keeps last video time |
| Resume | Audio resumes flowing; segmenter continues the open buffer |
| Seek | Content script sends `video-event: seek`; backend discards the open buffer + pending provisional (it will never be played again) |
| Speed change | Per-frame rate tracked; segment durations converted to video seconds; subtitles stay aligned |
| Fullscreen / theater | Overlay lives **inside** the player container, so it renders in both |
| Navigation (SPA) | `yt-navigate-finish` re-mounts the overlay and resets its state |

## Provisional vs. finalized segments

A segment cut by the window rule is *provisional* (`isFinal: false`): it is
transcribed and translated immediately for low latency. When silence (or the
next finalization) completes the sentence, the *final* segment is emitted
with `supersedesId` pointing at the provisional one; the renderer replaces
it. Overlap-duplicated leading words are trimmed by
`trim_leading_overlap` before translation, so nothing is duplicated.

## Permissions used (and why)

| Permission | Reason |
| --- | --- |
| `tabCapture` | Capture the YouTube tab's audio after the user's explicit click |
| `offscreen` | DOM+WebAudio context for capture/WebSocket (MV3 service workers cannot do either) |
| `storage` | Persist user settings (backend URL, font size, ...) |
| `scripting` | Re-inject the overlay into tabs already open before install/reload |
| Host `*://*.youtube.com/*` | Content script for the overlay + timing reader |
| Host `http://localhost/*`, `http://127.0.0.1/*` | Popup "Test connection" health check against your local backend |

No `<all_urls>`, no `tabs` (broad), no remote code. The service worker never
touches audio; the offscreen document has no access to page content; the
content script never touches audio.
