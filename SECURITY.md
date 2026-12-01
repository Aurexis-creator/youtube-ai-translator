# Security Policy

## Supported versions

| Version | Supported |
| --- | --- |
| 0.1.x | yes |

## Reporting a vulnerability

Please **do not** open a public issue for security problems.

Open a private security advisory via GitHub (Repository → Security →
Report a vulnerability) or email the maintainers listed in the repository
about page. You will get an answer within 7 days, followed by a fix and a
coordinated disclosure.

## Design guarantees

- **API keys never reach the browser.** The extension holds no keys, sends
  none, logs none. Providers authenticate from the backend `.env` only.
- **Local-first.** The backend binds to `127.0.0.1` and needs no
  registration or central service. Audio is transmitted only to the AI
  provider you configure, only during an active session.
- **Minimal permissions.** `tabCapture`, `offscreen`, `storage`,
  `scripting` + YouTube/localhost hosts only. No `<all_urls>`, no remote
  code, no `eval`. The service worker never handles audio; the offscreen
  document never reads page content.
- **User consent.** Capture starts only from an explicit popup click (also
  the browser-required gesture) and stops with Stop / tab close.
- **Hello-config whitelist.** WebSocket clients can only configure a fixed
  set of fields; unknown keys are dropped server-side.

## Known limitations (read before deploying)

- The backend has no authentication: anything on your machine can connect
  to `127.0.0.1:8765`. Do not expose it to the network; if you must, put an
  authenticating reverse proxy in front.
- The translation prompt is configurable — anyone with backend file access
  controls what the model is asked to do.
- Audio sent to third-party AI providers is subject to those providers'
  data policies. State this when recording/distributing content you do not
  own.

## Data handling

| Data | Where it lives | Lifetime |
| --- | --- | --- |
| Tab audio frames | RAM (offscreen ring buffer + backend queues) | seconds |
| Transcripts/translations | RAM (context window, last 6 segments) | per session |
| Settings | `chrome.storage.local` (your browser) | until cleared |
| API keys | backend `.env` file | until removed |

No telemetry. Nothing is written to disk by the backend except what
uvicorn/logs emit (configurable via `LOG_LEVEL`).
