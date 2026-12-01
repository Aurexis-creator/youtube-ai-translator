/**
 * YouTube AI Translator — subtitle renderer (content script part 1).
 *
 * Renders translated Persian subtitles directly inside the YouTube player
 * container so the overlay also appears in fullscreen and theater mode.
 * It never touches YouTube's own player controls.
 *
 * Synchronization model: the backend timestamps every subtitle segment on
 * the *video clock* (startMs/endMs). The renderer periodically reads
 * video.currentTime and shows the segment whose window contains the
 * current time — so pauses, seeks and speed changes stay in sync.
 */

(() => {
  if (window.__yaiRendererClassLoaded) return;
  window.__yaiRendererClassLoaded = true;

  const MAX_ENTRIES = 400; // live (audio) mode only
  const MAX_CAPTION_ENTRIES = 20000; // caption mode keeps the whole video
  const SHOW_GRACE_MS = 600; // keep a final subtitle visible slightly longer
  const LOOKBACK_MS = 150;
  const TICK_INTERVAL_MS = 200;

  class YAISubtitleRenderer {
    constructor() {
      this.rootEl = null;
      this.videoEl = null;
      this.container = null;
      this.statusChip = null;
      this.sourceLine = null;
      this.translatedLine = null;
      this.entries = new Map(); // id -> event
      this.settings = {
        fontSize: 20,
        position: 'bottom',
        showOriginal: false,
      };
      this._tickTimer = null;
      this._attached = false;
    }

    /* ----------------------------------------------------------- lifecycle */
    attach(playerEl, videoEl) {
      if (!playerEl) return;
      this.videoEl = videoEl || playerEl.querySelector('video') || document.querySelector('video');
      if (this.container && this._attached && this.rootEl === playerEl) return;

      this.detach();
      this.rootEl = playerEl;

      this.container = document.createElement('div');
      this.container.className = 'yai-overlay';
      this.container.dir = 'rtl';

      this.statusChip = document.createElement('div');
      this.statusChip.className = 'yai-status-chip';
      this.statusChip.style.display = 'none';

      this.sourceLine = document.createElement('div');
      this.sourceLine.className = 'yai-source-line';
      this.sourceLine.dir = 'ltr';
      this.sourceLine.style.display = 'none';

      this.translatedLine = document.createElement('div');
      this.translatedLine.className = 'yai-translated-line';
      this.translatedLine.dir = 'rtl';

      this.container.appendChild(this.statusChip);
      this.container.appendChild(this.sourceLine);
      this.container.appendChild(this.translatedLine);
      playerEl.appendChild(this.container);

      this._attached = true;
      this.applySettings(this.settings);
      this._startTicker();
    }

    detach() {
      this._stopTicker();
      if (this.container && this.container.parentNode) {
        this.container.parentNode.removeChild(this.container);
      }
      this.container = null;
      this._attached = false;
    }

    reset() {
      this.entries.clear();
      this._hideLines();
    }

    clear() {
      this.reset();
      this.setStatus(null);
    }

    /* -------------------------------------------------------------- events */
    applyEvent(event) {
      if (!event || !event.id) return;
      if (event.supersedesId && this.entries.has(event.supersedesId)) {
        this.entries.delete(event.supersedesId);
      }
      event._receivedAt = performance.now();
      this.entries.set(event.id, event);
      // Caption-mode cues (live === false) are the whole video: never evict them
      // (evicting the oldest-inserted ones removed the start of the video).
      if (event.live !== false && this.entries.size > MAX_ENTRIES) {
        for (const [id, candidate] of this.entries) {
          if (candidate.live !== false) {
            this.entries.delete(id);
            break;
          }
        }
      } else if (this.entries.size > MAX_CAPTION_ENTRIES) {
        this.entries.delete(this.entries.keys().next().value);
      }
      this._renderNow();
    }

    setStatus(status) {
      if (!this.statusChip) return;
      if (!status || !status.state || status.state === 'connected' || status.state === 'idle') {
        this.statusChip.style.display = 'none';
        return;
      }
      const labels = {
        connecting: 'در حال اتصال…',
        reconnecting: 'اتصال قطع شد، تلاش مجدد…',
        error: 'خطا در پردازش',
        demo: 'حالت دمو',
        stopped: 'متوقف شد',
      };
      this.statusChip.textContent = labels[status.state] || status.state;
      this.statusChip.className = 'yai-status-chip' + (status.state === 'error' ? ' yai-status-error' : '');
      this.statusChip.style.display = 'inline-block';
    }

    /* ------------------------------------------------------------ settings */
    applySettings(settings) {
      if (!settings) return;
      this.settings = { ...this.settings, ...settings };
      if (!this.container) return;
      this.container.classList.toggle('yai-position-top', this.settings.position === 'top');
      this.container.style.setProperty('--yai-font-size', `${Number(this.settings.fontSize) || 20}px`);
      this.sourceLine.style.display = this.settings.showOriginal ? 'block' : 'none';
    }

    /* -------------------------------------------------------------- render */
    _startTicker() {
      this._stopTicker();
      this._tickTimer = setInterval(() => this._renderNow(), TICK_INTERVAL_MS);
    }

    _stopTicker() {
      if (this._tickTimer) clearInterval(this._tickTimer);
      this._tickTimer = null;
    }

    _videoTimeMs() {
      return this.videoEl && !this.videoEl.paused ? this.videoEl.currentTime * 1000 : this.videoEl ? this.videoEl.currentTime * 1000 : null;
    }

    _pickActive() {
      const vms = this._videoTimeMs();
      if (vms == null) return null;
      let best = null;
      for (const event of this.entries.values()) {
        const start = Number(event.startMs) || 0;
        const end = Number(event.endMs) || start + 4000;
        if (vms >= start - LOOKBACK_MS && vms <= end + SHOW_GRACE_MS) {
          if (!best || event.seq > best.seq || (!best.isFinal && event.isFinal)) {
            best = event;
          }
        }
      }
      // Late events (live audio mode): LLM latency means a subtitle often
      // arrives after its video window passed. Show the newest one briefly.
      // Caption-mode events (live === false) are pre-timed and never use this.
      if (!best) {
        const now = performance.now();
        for (const event of this.entries.values()) {
          if (event.live === false) continue;
          const age = now - (event._receivedAt || 0);
          const hold = Math.max(3500, Math.min(8000, 1500 + (event.translated || '').length * 70));
          if (age <= hold && (!best || event.seq > best.seq)) best = event;
        }
      }
      // prune stale entries
      if (this.entries.size > 40) {
        for (const [id, event] of this.entries) {
          if (event.live === false) continue; // keep: the viewer may seek back
          if ((Number(event.endMs) || 0) < vms - 120000) this.entries.delete(id);
        }
      }
      return best;
    }

    _renderNow() {
      if (!this._attached) return;
      const active = this._pickActive();
      if (!active) {
        this._hideLines();
        return;
      }
      const translated = (active.translated || '').trim();
      const source = (active.source || '').trim();
      if (translated && this.translatedLine.textContent !== translated) {
        this.translatedLine.textContent = translated;
      }
      if (this.settings.showOriginal) {
        const src = source && !source.startsWith('(demo') ? source : '';
        if (this.sourceLine.textContent !== src) this.sourceLine.textContent = src;
        this.sourceLine.style.display = src ? 'block' : 'none';
      }
      this.container.classList.add('yai-visible');
    }

    _hideLines() {
      if (this.translatedLine) this.translatedLine.textContent = '';
      if (this.sourceLine) this.sourceLine.textContent = '';
      if (this.container) this.container.classList.remove('yai-visible');
    }
  }

  window.YAISubtitleRenderer = YAISubtitleRenderer;
})();