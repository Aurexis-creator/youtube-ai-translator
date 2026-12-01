/**
 * YouTube AI Translator — content script (part 2).
 *
 * Bridges the YouTube page with the extension: mounts the subtitle overlay
 * on watch pages, reports video clock timing (for subtitle sync), forwards
 * playback events (pause/seek/rate change) and applies incoming subtitle
 * events to the renderer.
 */

(() => {
  if (window.__yaiContentLoaded) return;
  window.__yaiContentLoaded = true;

  const TIMING_INTERVAL_MS = 250;
  let renderer = null;
  let currentVideo = null;
  let lastTimingSent = 0;

  const getVideo = () =>
    document.querySelector('video.html5-main-video') || document.querySelector('video');

  const getPlayer = () => {
    const video = getVideo();
    return (
      document.getElementById('movie_player') ||
      (video && video.closest('.html5-video-player')) ||
      (video && video.parentElement)
    );
  };

  const isWatchPage = () => location.pathname === '/watch' || location.pathname.startsWith('/shorts');

  function ensureRenderer() {
    if (!window.YAISubtitleRenderer) return null;
    if (!renderer) renderer = new window.YAISubtitleRenderer();
    return renderer;
  }

  function mountOverlay() {
    if (!isWatchPage()) {
      if (renderer) renderer.detach();
      return;
    }
    const player = getPlayer();
    const video = getVideo();
    if (!player || !video) return;
    const instance = ensureRenderer();
    if (!instance) return;
    instance.attach(player, video);
    if (currentVideo !== video) {
      if (currentVideo) detachVideoListeners(currentVideo);
      currentVideo = video;
      attachVideoListeners(video);
    }
  }

  /* ------------------------------------------------------------ messaging */

  function safeSend(message) {
    try {
      chrome.runtime.sendMessage({ ...message, target: 'background' }, () => {
        void chrome.runtime.lastError; // swallow "receiving end does not exist"
      });
    } catch {
      /* extension reloaded/invalidated */
    }
  }

  function sendTiming(force = false) {
    const video = currentVideo || getVideo();
    if (!video) return;
    const now = performance.now();
    if (!force && now - lastTimingSent < TIMING_INTERVAL_MS) return;
    lastTimingSent = now;
    safeSend({
      type: 'TIMING',
      videoTime: video.currentTime,
      rate: video.playbackRate,
      playing: !video.paused && !video.ended,
    });
  }

  function sendVideoEvent(event) {
    const video = currentVideo || getVideo();
    safeSend({
      type: 'VIDEO_EVENT',
      event,
      videoTime: video ? video.currentTime : 0,
      rate: video ? video.playbackRate : 1,
    });
  }

  function onSeeked() {
    sendVideoEvent('seek');
    sendTiming(true);
  }
  function onPlay() {
    sendVideoEvent('play');
    sendTiming(true);
  }
  function onPause() {
    sendVideoEvent('pause');
    sendTiming(true);
  }
  function onRateChange() {
    sendVideoEvent('ratechange');
    sendTiming(true);
  }
  function onTimeUpdate() {
    sendTiming();
  }

  function attachVideoListeners(video) {
    video.addEventListener('seeked', onSeeked);
    video.addEventListener('play', onPlay);
    video.addEventListener('pause', onPause);
    video.addEventListener('ratechange', onRateChange);
    video.addEventListener('timeupdate', onTimeUpdate);
  }

  function detachVideoListeners(video) {
    video.removeEventListener('seeked', onSeeked);
    video.removeEventListener('play', onPlay);
    video.removeEventListener('pause', onPause);
    video.removeEventListener('ratechange', onRateChange);
    video.removeEventListener('timeupdate', onTimeUpdate);
  }

  /* ------------------------------------------------ prepare / progress UI */

  const prepare = { active: false, wait: false, firstAt: 0, firstDone: 0 };
  let progressEl = null;
  let progressHideTimer = null;

  const faNum = (n) => Number(n).toLocaleString('fa-IR');

  function formatEta(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) return '';
    if (seconds < 10) return 'چند ثانیه';
    if (seconds < 60) return `حدود ${faNum(Math.round(seconds / 5) * 5)} ثانیه`;
    return `حدود ${faNum(Math.ceil(seconds / 60))} دقیقه`;
  }

  function showProgress(text, kind = 'busy') {
    const player = getPlayer();
    if (!player) return;
    if (progressHideTimer) {
      clearTimeout(progressHideTimer);
      progressHideTimer = null;
    }
    if (!progressEl || progressEl.parentNode !== player) {
      if (progressEl && progressEl.parentNode) progressEl.parentNode.removeChild(progressEl);
      progressEl = document.createElement('div');
      player.appendChild(progressEl);
    }
    progressEl.className = `yai-progress yai-progress-${kind}`;
    progressEl.textContent = text;
  }

  function hideProgress(delayMs = 0) {
    const run = () => {
      if (progressEl && progressEl.parentNode) progressEl.parentNode.removeChild(progressEl);
      progressEl = null;
      progressHideTimer = null;
    };
    if (progressHideTimer) clearTimeout(progressHideTimer);
    if (delayMs > 0) progressHideTimer = setTimeout(run, delayMs);
    else run();
  }

  function beginPrepare(wait) {
    prepare.active = true;
    prepare.wait = Boolean(wait);
    prepare.firstAt = 0;
    prepare.firstDone = 0;
    const video = getVideo();
    if (prepare.wait && video && !video.paused) video.pause();
    showProgress(
      prepare.wait ? 'در حال آماده‌سازی ترجمه… ویدیو پس از اتمام پخش می‌شود' : 'در حال آماده‌سازی ترجمه…',
    );
  }

  function onProgress(done, total) {
    if (!prepare.active || !total) return;
    const now = performance.now();
    if (done > 0 && !prepare.firstAt) {
      prepare.firstAt = now;
      prepare.firstDone = done;
    }
    let eta = '';
    if (prepare.firstAt && done > prepare.firstDone) {
      const rate = (done - prepare.firstDone) / ((now - prepare.firstAt) / 1000); // cues / second
      eta = formatEta((total - done) / rate);
    }
    const percent = Math.floor((done / total) * 100);
    showProgress(
      `ترجمه‌ی ویدیو: ${faNum(percent)}٪` + (eta ? ` — ${eta} دیگر` : ' — در حال محاسبه‌ی زمان…'),
    );
  }

  function releaseVideo() {
    const video = getVideo();
    if (prepare.wait && video && video.paused) {
      video.play().catch(() => showProgress('آماده شد ✓ — دکمه‌ی Play را بزنید', 'ok'));
    }
  }

  function finishPrepare(ok, detail) {
    if (!prepare.active) return;
    if (ok) {
      showProgress('ترجمه آماده شد ✓', 'ok');
      hideProgress(3500);
    } else {
      showProgress(`ترجمه کامل نشد${detail ? ` (${detail})` : ''} — زیرنویس‌های آماده نمایش داده می‌شوند`, 'error');
      hideProgress(8000);
    }
    releaseVideo();
    prepare.active = false;
  }

  /* --------------------------------------------------------- incoming msgs */

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message || message.target !== 'content') return undefined;
    switch (message.type) {
      case 'GET_CUES':
        if (!window.YAICaptions) {
          sendResponse({ ok: false, error: 'captions module not loaded' });
          return false;
        }
        window.YAICaptions.fetchCues(message.videoId, message.languages || ['en'])
          .then((cues) => sendResponse({ ok: true, cues }))
          .catch((err) => sendResponse({ ok: false, error: String((err && err.message) || err) }));
        return true; // async response
      case 'SUBTITLE_EVENT':
        if (renderer) {
          renderer.applyEvent(message.event);
          renderer.setStatus(null);
        }
        break;
      case 'PREPARE_BEGIN':
        beginPrepare(message.wait);
        break;
      case 'PROGRESS':
        onProgress(message.done, message.total);
        break;
      case 'SUBTITLES_READY':
        finishPrepare(true);
        break;
      case 'PREPARE_FAILED':
        finishPrepare(false, message.detail);
        break;
      case 'TRANSLATION_STOPPED':
        prepare.active = false;
        hideProgress(0);
        if (renderer) {
          renderer.clear();
          renderer.setStatus({ state: 'stopped' });
        }
        break;
      case 'SETTINGS_UPDATED':
        if (renderer) renderer.applySettings(message.settings);
        break;
      default:
        break;
    }
    return undefined;
  });

  /* ------------------------------------------------------ video changed */

  function currentVideoId() {
    if (location.pathname.startsWith('/shorts/')) return location.pathname.split('/')[2] || null;
    return new URLSearchParams(location.search).get('v');
  }

  let lastVideoId = currentVideoId();
  function onVideoChanged() {
    const id = currentVideoId();
    if (!id || id === lastVideoId) return;
    lastVideoId = id;
    if (renderer) renderer.reset();
    if (prepare.active || progressEl) beginPrepare(prepare.wait);
    safeSend({ type: 'VIDEO_CHANGED', videoId: id });
  }

  /* ---------------------------------------------------------------- init */

  async function init() {
    let settings = {};
    try {
      const stored = await chrome.storage.local.get([
        'fontSize',
        'position',
        'showOriginal',
      ]);
      settings = stored;
    } catch {
      /* defaults */
    }
    const instance = ensureRenderer();
    if (instance) instance.applySettings(settings);
    mountOverlay();

    // YouTube is a SPA: re-mount after navigations between videos.
    window.addEventListener('yt-navigate-finish', () => {
      setTimeout(mountOverlay, 300);
      onVideoChanged();
    });
    window.addEventListener('yt-page-data-updated', () => {
      setTimeout(mountOverlay, 200);
    });
  }

  init();
})();
