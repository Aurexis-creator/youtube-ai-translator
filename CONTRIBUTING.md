# Contributing to YouTube AI Translator

Thanks for considering a contribution! This guide explains the setup, the
conventions and the fastest paths to a merged PR.

## Development setup

```bash
git clone https://github.com/<your-org>/youtube-ai-translator.git
cd youtube-ai-translator

python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

cp .env.example .env      # local config; never committed

pytest                    # 73 tests, no API key needed
python -m ruff check .    # lint
```

Extension development:

1. `chrome://extensions` → Developer mode → **Load unpacked** → `extension/`
2. After every code change, click the reload icon on the extension card and
   refresh the YouTube tab.
3. Use **Demo mode** while working on the overlay/renderer — no API key
   needed.

## Project conventions

- **Python**: ruff-clean (line length 100), type hints on public functions,
  docstrings on modules. Core must stay provider-independent — no direct
  provider imports outside `providers/` and `backend/services/manager.py`.
- **JavaScript**: plain ES2017+, no build step, no external runtime deps.
  Every `*.js` file must pass `node --check`. Extension contexts only talk
  through typed messages (`target: 'background' | 'offscreen' | 'content' |
  'popup'`).
- **Protocol changes** require updating `docs/PROTOCOL.md` and both ends in
  the same PR.
- **No real API keys, video URLs from private sources, or personal data in
  tests, logs or docs.**

## Good first contributions

- New providers (see `docs/PROVIDERS.md`) — especially Whisper-compatible
  transcription
- Latency: smaller windows without quality loss, smarter overlap trimming
- Overlay: bundled Persian font option, subtitle styles, max-line wrapping
- Tests: fast-speech simulation, multi-speaker segmentation
- Docs: translating more of them

## Pull request checklist

- [ ] Tests added/updated (`pytest` green)
- [ ] `python -m ruff check .` clean
- [ ] All extension JS passes `node --check`
- [ ] Manifest changes documented (permissions rationale in PR description)
- [ ] Docs updated (README, ARCHITECTURE, PROTOCOL, PROVIDERS as applicable)
- [ ] No secrets in the diff

## Commit style

`area: short imperative summary`

Examples: `backend: add session stats endpoint`, `extension: fix overlay
z-index in fullscreen`, `providers: add whisper transcription adapter`.

## Reporting bugs

Open an issue with the bug template. Backend logs and the popup status
sequence (Connecting → Capturing → ...) make bugs fixable in minutes instead
of days.
