/**
 * YouTube AI Translator — popup logic.
 *
 * The Start button must run inside the popup because chrome.tabCapture
 * requires a direct user gesture; the resulting stream id is handed to the
 * background worker which forwards it to the offscreen document.
 */

const DEFAULT_SETTINGS = {
  backendUrl: 'ws://localhost:8765/ws',
  mode: 'captions',
  waitForFull: true,
  sourceLanguage: 'en',
  targetLanguage: 'fa',
  transcriptionProvider: 'airouter',
  translationProvider: 'airouter',
  demoMode: false,
  fontSize: 20,
  position: 'bottom',
  showOriginal: false,
};

const $ = (selector) => document.querySelector(selector);

const els = {
  start: $('#start-btn'),
  stop: $('#stop-btn'),
  error: $('#error-box'),
  status: $('#conn-status'),
  sessionInfo: $('#session-info'),
  testConn: $('#test-conn'),
  testResult: $('#test-result'),
  fontSizeValue: $('#font-size-value'),
  dlSrt: $('#dl-srt'),
  dlSrtBi: $('#dl-srt-bi'),
  clearCache: $('#clear-cache'),
  dlResult: $('#dl-result'),
};

let settings = { ...DEFAULT_SETTINGS };

/* ------------------------------------------------------------- settings */

async function loadSettings() {
  try {
    const stored = await chrome.storage.local.get(Object.keys(DEFAULT_SETTINGS));
    settings = { ...DEFAULT_SETTINGS, ...stored };
  } catch {
    settings = { ...DEFAULT_SETTINGS };
  }
  // Providers that no longer exist (e.g. "gemini", "openai" saved earlier).
  const validProviders = ['airouter', 'custom'];
  if (!validProviders.includes(settings.transcriptionProvider)) {
    settings.transcriptionProvider = DEFAULT_SETTINGS.transcriptionProvider;
  }
  if (!validProviders.includes(settings.translationProvider)) {
    settings.translationProvider = DEFAULT_SETTINGS.translationProvider;
  }
  $('#backend-url').value = settings.backendUrl;
  $('#mode').value = settings.mode;
  $('#wait-full').checked = Boolean(settings.waitForFull);
  $('#source-language').value = settings.sourceLanguage;
  $('#target-language').value = settings.targetLanguage;
  $('#transcription-provider').value = settings.transcriptionProvider;
  $('#translation-provider').value = settings.translationProvider;
  $('#demo-mode').checked = Boolean(settings.demoMode);
  $('#font-size').value = settings.fontSize;
  els.fontSizeValue.textContent = String(settings.fontSize);
  $('#position').value = settings.position;
  $('#show-original').checked = Boolean(settings.showOriginal);
}

async function saveSettings() {
  settings = {
    backendUrl: $('#backend-url').value.trim() || DEFAULT_SETTINGS.backendUrl,
    mode: $('#mode').value,
    waitForFull: $('#wait-full').checked,
    sourceLanguage: $('#source-language').value,
    targetLanguage: $('#target-language').value,
    transcriptionProvider: $('#transcription-provider').value,
    translationProvider: $('#translation-provider').value,
    demoMode: $('#demo-mode').checked,
    fontSize: Number($('#font-size').value),
    position: $('#position').value,
    showOriginal: $('#show-original').checked,
  };
  await chrome.storage.local.set(settings);
  chrome.runtime.sendMessage(
    { target: 'background', type: 'SETTINGS_UPDATED', settings },
    () => void chrome.runtime.lastError,
  );
}

/* --------------------------------------------------------------- status */

function setStatus(status) {
  const state = (status && status.state) || 'idle';
  const labels = {
    idle: 'Idle',
    ready: 'Ready',
    connecting: 'Connecting…',
    'loading-transcript': 'Fetching captions…',
    translating: 'Translating captions…',
    'subtitles-ready': 'Subtitles ready',
    reconnecting: 'Reconnecting…',
    capturing: 'Capturing audio',
    connected: 'Connected',
    'demo-complete': 'Demo finished',
    stopped: 'Stopped',
    error: 'Error',
  };
  els.status.textContent = labels[state] || state;
  els.status.className = `status status-${state}`;
  if (status && status.detail) {
    els.sessionInfo.textContent = status.detail;
  }
}

function showError(message) {
  els.error.textContent = message;
  els.error.hidden = false;
}

function clearError() {
  els.error.hidden = true;
  els.error.textContent = '';
}

/* ----------------------------------------------------------- start/stop */

function videoIdFromUrl(url) {
  try {
    const u = new URL(url);
    if (u.pathname.startsWith('/shorts/')) return u.pathname.split('/')[2] || null;
    return u.searchParams.get('v');
  } catch {
    return null;
  }
}

async function startTranslation() {
  clearError();
  await saveSettings();

  let tab;
  try {
    [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  } catch (err) {
    showError(`Cannot find the active tab: ${err.message}`);
    return;
  }
  if (!tab || !tab.url || !/https?:\/\/(www\.)?youtube\.com\/(watch|shorts)/.test(tab.url)) {
    showError('Open a YouTube video tab first, then click Start Translation.');
    return;
  }

  // Caption mode needs no audio capture: only the video id.
  let streamId = null;
  const videoId = videoIdFromUrl(tab.url);
  if (settings.mode === 'captions') {
    if (!videoId) {
      showError('Could not read the video id from this tab.');
      return;
    }
  } else {
    // getMediaStreamId needs the user gesture from this button click.
    try {
      // NOTE: do NOT pass consumerTabId. That restricts the stream id to
      // getUserMedia() calls made from that tab, but we consume it in the
      // offscreen document, which makes Chrome fail with
      // "Error starting tab capture". Without it, any page of this extension
      // (the offscreen document) may consume the id.
      streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tab.id });
    } catch (err) {
      showError(`Tab capture failed: ${err.message}. Click Start directly after opening the popup.`);
      return;
    }
  }

  els.start.disabled = true;
  try {
    const response = await chrome.runtime.sendMessage({
      target: 'background',
      type: 'START_REQUEST',
      streamId,
      videoId,
      tabId: tab.id,
      settings,
    });
    if (!response || !response.ok) {
      showError((response && response.error) || 'Could not start translation.');
      els.start.disabled = false;
      return;
    }
    setStatus(response.status && response.status.state ? response.status : { state: 'connecting' });
    els.stop.disabled = false;
  } catch (err) {
    showError(String(err.message || err));
    els.start.disabled = false;
  }
}

async function stopTranslation() {
  clearError();
  try {
    await chrome.runtime.sendMessage({ target: 'background', type: 'STOP_REQUEST' });
  } catch (err) {
    showError(String(err.message || err));
  }
  els.start.disabled = false;
  els.stop.disabled = true;
  setStatus({ state: 'idle' });
}

/* -------------------------------------------------------- backend health */

async function testConnection() {
  els.testResult.textContent = 'Testing…';
  try {
    const healthUrl = settings.backendUrl
      .replace(/^ws(s?):\/\//, 'http$1://')
      .replace(/\/ws\/?$/, '/api/health');
    const response = await fetch(healthUrl, { method: 'GET' });
    const data = await response.json();
    els.testResult.textContent =
      `OK — backend v${data.version} (9Router: ${data.airouterConfigured ? 'configured' : 'AIROUTER_COMBO not set'})`;
  } catch (err) {
    els.testResult.textContent =
      'Not reachable. Start the backend first: uvicorn backend.main:app --port 8765';
  }
}

/* ------------------------------------------------- saved subtitles (.srt) */

function backendHttpBase() {
  return settings.backendUrl.replace(/^ws(s?):\/\//, 'http$1://').replace(/\/ws\/?$/, '');
}

async function activeVideoId() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab && tab.url ? videoIdFromUrl(tab.url) : null;
}

async function downloadSubtitles(bilingual) {
  els.dlResult.textContent = '';
  const videoId = await activeVideoId();
  if (!videoId) {
    els.dlResult.textContent = 'Open a YouTube video tab first.';
    return;
  }
  const lang = settings.targetLanguage || 'fa';
  const url = `${backendHttpBase()}/api/subtitles/${encodeURIComponent(videoId)}?lang=${encodeURIComponent(lang)}` +
    (bilingual ? '&bilingual=true' : '');
  try {
    const response = await fetch(url);
    if (response.status === 404) {
      els.dlResult.textContent = 'Nothing saved for this video yet: click Start Translation and let it finish.';
      return;
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const blob = await response.blob();
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = `${videoId}.${lang}${bilingual ? '.bilingual' : ''}.srt`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    els.dlResult.textContent = 'Downloaded. Keep the file name equal to your video file to auto-load it in the player.';
  } catch (err) {
    els.dlResult.textContent = `Could not download (${err.message}). Is the backend running?`;
  }
}

async function clearSavedTranslation() {
  els.dlResult.textContent = '';
  const videoId = await activeVideoId();
  if (!videoId) {
    els.dlResult.textContent = 'Open a YouTube video tab first.';
    return;
  }
  const lang = settings.targetLanguage || 'fa';
  try {
    const response = await fetch(
      `${backendHttpBase()}/api/cache/${encodeURIComponent(videoId)}?lang=${encodeURIComponent(lang)}`,
      { method: 'DELETE' },
    );
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    els.dlResult.textContent = data.deleted
      ? 'Saved translation deleted. The next Start translates this video again.'
      : 'Nothing was saved for this video.';
  } catch (err) {
    els.dlResult.textContent = `Could not delete (${err.message}). Is the backend running?`;
  }
}

/* ------------------------------------------------------------------ init */

document.addEventListener('DOMContentLoaded', async () => {
  await loadSettings();

  document.querySelectorAll('select, input').forEach((el) => {
    el.addEventListener('change', saveSettings);
    el.addEventListener('input', saveSettings);
  });
  $('#font-size').addEventListener('input', (event) => {
    els.fontSizeValue.textContent = event.target.value;
  });

  els.start.addEventListener('click', startTranslation);
  els.stop.addEventListener('click', stopTranslation);
  els.testConn.addEventListener('click', testConnection);
  els.dlSrt.addEventListener('click', () => downloadSubtitles(false));
  els.dlSrtBi.addEventListener('click', () => downloadSubtitles(true));
  els.clearCache.addEventListener('click', clearSavedTranslation);

  chrome.runtime.onMessage.addListener((message) => {
    if (message && message.target === 'popup' && message.type === 'STATUS_UPDATE') {
      setStatus(message.status || {});
      if (message.status && message.status.state === 'idle') {
        els.start.disabled = false;
        els.stop.disabled = true;
      }
    }
    return undefined;
  });

  chrome.runtime.sendMessage(
    { target: 'background', type: 'GET_STATUS' },
    (response) => {
      if (chrome.runtime.lastError) return;
      if (response && response.ok) {
        setStatus(response.status);
        els.stop.disabled = !response.capturing;
        els.start.disabled = response.capturing;
      }
    },
  );
});
