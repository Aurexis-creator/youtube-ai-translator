# WebSocket Protocol (v1)

Endpoint: `ws://127.0.0.1:8765/ws`

Two frame kinds on the same connection:

- **Binary frames** = raw PCM16 mono audio, 16 000 Hz, any chunk size (~200 ms from the extension).
- **Text frames** = JSON control/event messages (UTF-8, `ensure_ascii=False`).

## Handshake

The **first** text message must be `hello`; anything else gets an `error` with `code: "handshake"` and the connection is closed (1008).

```json
// client -> server
{
  "type": "hello",
  "config": {
    "sourceLanguage": "en",
    "targetLanguage": "fa",
    "transcriptionProvider": "airouter",
    "translationProvider": "airouter",
    "demo": false,
    "demoInterval": 3.0,
    "demoCount": 10
  }
}
```

Only the keys above are honored (whitelisted + type-checked); unknown keys are dropped, so the client can never configure anything insecure.

```json
// server -> client
{
  "type": "session",
  "sessionId": "b19c0f7e21a4",
  "demo": false,
  "transcriptionProvider": "airouter",
  "translationProvider": "airouter",
  "sourceLanguage": "en",
  "targetLanguage": "fa"
}
```

Provider API keys are **never** part of the protocol — they live in the backend `.env` only.

## Client messages

| Message | Fields | Purpose |
| --- | --- | --- |
| `timing` | `videoTime` (s), `rate`, `playing` | ~4 Hz video clock sampling; used to timestamp segments on the video timeline and to handle playback speed |
| `video-event` | `event`: `seek` \| `play` \| `pause` \| `ratechange`, `videoTime`, `rate` | Playback events; `seek` makes the backend discard the open audio buffer + pending provisional segment |
| `ping` | — | Liveness check; server replies `pong` |
| `stop` | — | Clean end; server replies `status: stopped` and closes |

## Server messages

| Message | Fields | Purpose |
| --- | --- | --- |
| `subtitle` | see below | One translated segment |
| `status` | `state`, `detail?` | `error` (transcription/translation failure, session continues), `demo-complete`, `stopped` |
| `pong` | — | Ping reply |
| `error` | `code`, `message` | Protocol problems |

### Subtitle event

```json
{
  "type": "subtitle",
  "seq": 42,                    // monotonic per session
  "id": "seg-7",                // stable segment id (renderer key)
  "startMs": 152340.5,          // video clock
  "endMs": 158620.0,
  "source": "Now let's configure the Docker container...",
  "translated": "حالا بیایید کانتینر داکر را پیکربندی کنیم...",
  "isFinal": true,              // false = provisional fragment
  "supersedesId": "seg-6",      // when this final replaces a provisional
  "language": "fa"
}
```

Renderer contract:

- Keep events by `id`; when `supersedesId` arrives, delete that entry first.
- Show the event whose `[startMs - 150, endMs + 600]` window contains the current `videoTime * 1000`; prefer finalized entries with the highest `seq`.
- After a `seek` video-event, clear the display until video time re-enters a known window.

## Reconnection

The extension reconnects with exponential backoff (1s → 15s) and sends a fresh `hello` (the backend session is per-connection). Up to ~10 s of audio captured while disconnected is buffered in the offscreen document and flushed after reconnection; older audio is dropped (it can no longer be aligned reliably).

## Guarantees enforced backend-side

- Sequential per-session processing ⇒ correct ordering (monotonic `seq`)
- One translation per segment id ⇒ no duplicate translations
- Overlap trimming between consecutive transcripts ⇒ no duplicated sentences
- Video-clock timestamps ⇒ subtitle sync across pause/seek/speed changes
