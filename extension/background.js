/**
 * YouTube AI Translator — background service worker (MV3).
 *
 * Responsibilities:
 *  - orchestrates start/stop of capture (popup -> background -> offscreen),
 *  - creates/closes the offscreen document that owns the audio capture,
 *  - relays video timing events (content script) and subtitle events
 *    (offscreen WebSocket) between extension contexts,
 *  - keeps the toolbar badge in sync.
 *
 * The service worker deliberately does NOT touch audio frames: the
 * offscreen document owns capture and the WebSocket connection.
 */

const OFFSCREEN_URL = 'offscreen.html';
const state = {
  tabId: null,
  mode: 'audio',
  capturing: false,
  lastStatus: { state: 'idle', detail: '' },
};

/* ------------------------------------------------------------------ utils */

async function hasOffscreenDocument() {
  const contexts = await chrome.runtime.getContexts({
    contextTypes: ['OFFSCREEN_DOCUMENT'],
  });
  return contexts.length > 0;
}

async function ensureOffscreenDocument() {
  if (await hasOffscreenDocument()) return;
  await chrome.offscreen.createDocument({
    url: OFFSCREEN_URL,
    // USER_MEDIA is required for getUserMedia inside the offscreen document;
    // AUDIO_PLAYBACK covers playing the captured stream back to the user.
    reasons: [chrome.offscreen.Reason.USER_MEDIA, chrome.offscreen.Reason.AUDIO_PLAYBACK],
    justification:
      'Captures tab audio via getUserMedia (chrome.tabCapture) for live subtitles and plays it back so the user keeps hearing the video.',
  });
}

async function closeOffscreenDocument() {
  if (await hasOffscreenDocument()) {
    await chrome.offscreen.closeDocument();
  }
}

async function sendToOffscreen(message) {
  try {
    return await chrome.runtime.sendMessage({ ...message, target: 'offscreen' });
  } catch (err) {
    console.warn('[yai] offscreen message failed:', err && err.message);
    return { ok: false, error: String((err && err.message) || err) };
  }
}

/** Ask the YouTube tab to fetch captions in the browser (avoids backend IP blocks). */
async function requestCuesFromTab(tabId, videoId, language) {
  if (tabId == null || !videoId) return null;
  try {
    const response = await chrome.tabs.sendMessage(tabId, {
      target: 'content',
      type: 'GET_CUES',
      videoId,
      languages: [language || 'en', 'en'],
    });
    if (response && response.ok && Array.isArray(response.cues) && response.cues.length) {
      return response.cues;
    }
    console.warn('[yai] in-browser captions failed:', response && response.error);
  } catch (err) {
    console.warn('[yai] in-browser captions unavailable:', err && err.message);
  }
  return null;
}

async function sendToContent(tabId, message) {
  if (tabId == null) return;
  try {
    await chrome.tabs.sendMessage(tabId, { ...message, target: 'content' });
  } catch {
    /* content script not ready (navigation, extension reload) — safe to ignore */
  }
}

async function broadcastStatus(status) {
  state.lastStatus = { ...state.lastStatus, ...status };
  try {
    await chrome.runtime.sendMessage({
      target: 'popup',
      type: 'STATUS_UPDATE',
      status: state.lastStatus,
      capturing: state.capturing,
    });
  } catch {
    /* popup may be closed */
  }
}

async function setContentScripts(tabId) {
  // The manifest declares content scripts for fresh page loads; this makes
  // Start work on tabs that were already open before install/reload.
  try {
    await chrome.scripting.insertCSS({ target: { tabId }, files: ['subtitle.css'] });
  } catch {
    /* already inserted or unsupported frame state */
  }
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      files: ['subtitle-renderer.js', 'captions-fetch.js', 'content.js'],
    });
  } catch {
    /* already injected (guarded by window.__yaiLoaded) or restricted page */
  }
}

/* ---------------------------------------------------------------- handlers */

async function handleStart({ streamId, videoId, tabId, settings }, sendResponse) {
  if (state.capturing) {
    sendResponse({ ok: false, error: 'Translation is already running.' });
    return;
  }
  const captionMode = settings && settings.mode === 'captions';
  if (!captionMode && !streamId) {
    sendResponse({ ok: false, error: 'Missing tab capture stream id.' });
    return;
  }
  try {
    // Create the offscreen document FIRST so the one-shot capture stream id
    // is consumed quickly (they expire within a few seconds).
    await ensureOffscreenDocument();
    await setContentScripts(tabId);
    const cues = captionMode
      ? await requestCuesFromTab(tabId, videoId, settings && settings.sourceLanguage)
      : null;
    const response = await sendToOffscreen({ type: 'START', streamId, videoId, settings, tabId, cues });
    if (!response || !response.ok) {
      await closeOffscreenDocument();
      sendResponse({
        ok: false,
        error: (response && response.error) || 'Could not start audio capture.',
      });
      return;
    }
    state.tabId = tabId;
    state.mode = captionMode ? 'captions' : 'audio';
    state.sourceLanguage = (settings && settings.sourceLanguage) || 'en';
    state.capturing = true;
    if (captionMode) {
      sendToContent(tabId, { type: 'PREPARE_BEGIN', wait: Boolean(settings && settings.waitForFull) });
    }
    chrome.action.setBadgeText({ text: 'ON' });
    chrome.action.setBadgeBackgroundColor({ color: '#10b981' });
    sendResponse({ ok: true, status: state.lastStatus });
  } catch (err) {
    console.error('[yai] start failed:', err);
    await closeOffscreenDocument();
    sendResponse({ ok: false, error: String((err && err.message) || err) });
  }
}

async function handleStop(sendResponse) {
  try {
    await sendToOffscreen({ type: 'STOP' });
  } finally {
    await closeOffscreenDocument();
    state.capturing = false;
    state.tabId = null;
    chrome.action.setBadgeText({ text: '' });
    await broadcastStatus({ state: 'idle', detail: '' });
    if (state.tabId !== null) {
      await sendToContent(state.tabId, { type: 'TRANSLATION_STOPPED' });
    }
    try {
      const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
      for (const tab of tabs || []) {
        await sendToContent(tab.id, { type: 'TRANSLATION_STOPPED' });
      }
    } catch {
      /* ignore */
    }
    if (sendResponse) sendResponse({ ok: true });
  }
}

/* ------------------------------------------------------------- listeners */

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || message.target !== 'background') return undefined;

  switch (message.type) {
    case 'START_REQUEST':
      handleStart(message, sendResponse);
      return true; // async response

    case 'STOP_REQUEST':
      handleStop(sendResponse);
      return true;

    case 'GET_STATUS':
      // Pre-warm the offscreen document while the popup is open, so Start
      // does not waste stream-id lifetime on creating it.
      ensureOffscreenDocument().catch(() => {});
      sendResponse({ ok: true, capturing: state.capturing, status: state.lastStatus });
      return false;

    case 'TIMING':
    case 'VIDEO_EVENT':
      if (state.capturing) {
        sendToOffscreen({ type: message.type, ...message });
      }
      return false;

    // the viewer navigated to another video inside the same tab (caption mode)
    case 'VIDEO_CHANGED':
      if (state.capturing && state.mode === 'captions' && sender.tab && sender.tab.id === state.tabId) {
        requestCuesFromTab(state.tabId, message.videoId, state.sourceLanguage).then((cues) =>
          sendToOffscreen({ type: 'VIDEO_CHANGED', videoId: message.videoId, cues }),
        );
      }
      return false;

    // from offscreen -------------------------------------------------------
    case 'SUBTITLE_EVENT':
      if (state.capturing && state.tabId != null) {
        sendToContent(state.tabId, { type: 'SUBTITLE_EVENT', event: message.event });
      }
      return false;

    case 'PROGRESS':
      if (state.capturing && state.tabId != null) {
        sendToContent(state.tabId, { type: 'PROGRESS', done: message.done, total: message.total });
      }
      return false;

    case 'STATUS_UPDATE':
      broadcastStatus(message.status || {});
      if (state.capturing && state.mode === 'captions' && state.tabId != null && message.status) {
        if (message.status.state === 'subtitles-ready') {
          sendToContent(state.tabId, { type: 'SUBTITLES_READY' });
        } else if (message.status.state === 'error') {
          sendToContent(state.tabId, { type: 'PREPARE_FAILED', detail: message.status.detail || '' });
        }
      }
      return false;

    // from popup -----------------------------------------------------------
    case 'SETTINGS_UPDATED':
      if (state.capturing && state.tabId != null) {
        sendToContent(state.tabId, { type: 'SETTINGS_UPDATED', settings: message.settings });
      }
      return false;

    default:
      return false;
  }
});

chrome.tabs.onRemoved.addListener((tabId) => {
  if (state.capturing && tabId === state.tabId) {
    handleStop(null);
  }
});

chrome.runtime.onInstalled.addListener(() => {
  chrome.action.setBadgeText({ text: '' });
});
