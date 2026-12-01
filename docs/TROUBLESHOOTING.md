# Troubleshooting

## Extension / capture

**"Tab capture failed: ..." when clicking Start**
- `tabCapture` needs a fresh user gesture: open the popup and click Start
  directly. Reload the YouTube tab if the error persists.
- YouTube must be a normal (non-incognito) tab with a watch URL.

**No sound after starting translation**
- Expected mechanism: tab capture temporarily silences the tab and the
  offscreen document plays the audio back. If playback stops entirely, close
  and reopen the popup (Stop → Start) or reload the tab.
- Check that the browser output device is not muted.

**Subtitles do not appear**
1. Popup status should progress: `Connecting…` → `Capturing audio` → subtitles.
2. Run the backend and click **Test backend connection** in the popup.
3. Try **Demo mode** (API Configuration → Demo mode) — if demo subtitles
   appear, the overlay works and the problem is transcription/translation.
4. The video must actually be playing; a paused video produces no audio.

**Subtitles drift after seeking**
- Backend discards buffered audio on seek. A slight gap right after a seek
  is expected; the next segment re-aligns. Persistent drift → report with
  backend logs (see below).

## Backend

**`AIROUTER_COMBO is not set` on connect**
- The session uses the `airouter` provider but no combo/model is configured.
  Set `AIROUTER_COMBO` (combo name or model id from the 9Router dashboard)
  in `.env`, restart uvicorn, and make sure 9Router is running on
  `http://localhost:20128`.

**`401` / `Invalid API key` from 9Router**
- The key must be a 9Router key created under Dashboard → API Keys, sent as
  `Authorization: Bearer <key>`. Check `curl http://localhost:20128/v1/models
  -H "Authorization: Bearer <key>"` lists your combo/model.

**9Router transcription fails but translation works**
- The model behind your combo is likely text-only (most coding models do not
  accept audio). Either pick an audio-capable model for transcription via
  `AIROUTER_TRANSCRIPTION_MODEL` and
  `AIROUTER_TRANSCRIPTION_MODE=chat`, or point the mode `transcriptions` at a
  Whisper-compatible endpoint. (Captions mode needs no audio model.)

**`429` / rate-limit warnings in logs**
- Free-tier quota of a provider behind 9Router. Add another provider to the
  combo, or use a larger `TRANSCRIPT_BATCH_SIZE` (fewer, bigger requests).

**Port already in use**
- `BACKEND_PORT` is 8765 by default: change it in `.env` **and** in the
  popup's Backend URL (`ws://localhost:<port>/ws`).

**Check what the server sees**

```bash
curl http://127.0.0.1:8765/api/health   # status, configured key, models
curl http://127.0.0.1:8765/api/sessions # active sessions (0 when idle)
```

Backend logs (`uvicorn` output) include session creation/removal, retries
and seek resets. Attach them (redacted) when filing a bug.

## Translation quality

- Sentences split mid-thought → increase `MAX_WINDOW_SECONDS` or
  `SILENCE_SECONDS`; very talkative speakers finish fewer sentences per
  window.
- Terminology inconsistent → add terms to `GLOSSARY` or override
  `TRANSLATION_PROMPT` (keep the "output only the translation" rule).
- Code/commands mangled → make sure the default prompt is in use (it keeps
  Latin identifiers as-is).
- Use the popup's **Show original English line** to compare source vs.
  translation while tuning.

## Performance

- High CPU from resampling is unlikely (linear interpolation, 16 kHz mono);
  if the fan spins, close other extension-heavy tabs.
- For 2x+ playback speeds expect somewhat worse transcription accuracy —
  the audio arrives time-compressed; there is no slow-down step in v0.1.

## Reset everything

1. Popup → Stop Translation
2. Stop uvicorn (Ctrl+C), start it again
3. `chrome://extensions` → reload the extension
4. Reload the YouTube tab
