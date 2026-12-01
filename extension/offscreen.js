/**
 * YouTube AI Translator — offscreen document (module).
 *
 * Responsibilities:
 *  - consume the tabCapture stream id and start audio frames (audio-capture.js),
 *  - hold the WebSocket connection to the local backend with automatic
 *    reconnection (exponential backoff) and a short audio ring buffer so a
 *    network blip does not lose more than ~10 s of audio,
 *  - forward backend subtitle events to the background worker,
 *  - forward video timing/playback events to the backend.
 */

import { TabAudioCapturer } from './audio-capture.js';

const RING_BUFFER_MAX_SECONDS = 10;
const RECONNECT_MAX_DELAY_MS = 15000;

let capturer = null;
let socket = null;
let settings = {};
let ringBuffer = []; // audio frames captured while disconnected
let ringSeconds = 0;
let stopped = true;
let pendingCues = null; // caption rows fetched by the browser: [[startMs, endMs, text], ...]
let lastTiming = { videoTime: null, rate: 1, playing: false };

/* ------------------------------------------------------------------ state */

function reportStatus(state, detail = '') {
  chrome.runtime.sendMessage(
    { target: 'background', type: 'STATUS_UPDATE', status: { state, detail } },
    () => void chrome.runtime.lastError,
  );
}

function forwardProgress(data) {
  chrome.runtime.sendMessage(
    { target: 'background', type: 'PROGRESS', done: data.done, total: data.total },
    () => void chrome.runtime.lastError,
  );
}

function forwardSubtitle(event) {
  chrome.runtime.sendMessage(
    { target: 'background', type: 'SUBTITLE_EVENT', event },
    () => void chrome.runtime.lastError,
  );
}

/* -------------------------------------------------------------- websocket */

class SubtitleSocket {
  constructor(url, { onEvent, onState }) {
    this.url = url;
    this.onEvent = onEvent;
    this.onState = onState;
    this.ws = null;
    this.stopped = false;
    this.attempt = 0;
    this.helloSent = false;
  }

  connect() {
    if (this.stopped) return;
    this.onState(this.attempt === 0 ? 'connecting' : 'reconnecting');
    let ws;
    try {
      ws = new WebSocket(this.url);
      ws.binaryType = 'arraybuffer';
    } catch (err) {
      this._scheduleReconnect();
      return;
    }
    this.ws = ws;

    ws.onopen = () => {
      this.attempt = 0;
      this.helloSent = true;
      ws.send(JSON.stringify({ type: 'hello', config: buildHelloConfig(settings) }));
      sendCues();
      this.onState('connected');
      flushRingBuffer();
    };

    ws.onmessage = (message) => {
      try {
        const data = JSON.parse(message.data);
        if (data.type === 'subtitle') this.onEvent(data);
        else if (data.type === 'status') this.onState(data.state, data.detail);
        else if (data.type === 'progress') forwardProgress(data);
      } catch {
        /* ignore malformed frame */
      }
    };

    ws.onclose = () => {
      this.ws = null;
      if (!this.stopped) this._scheduleReconnect();
    };

    ws.onerror = () => {
      try {
        ws.close();
      } catch {
        /* noop */
      }
    };
  }

  _scheduleReconnect() {
    if (this.stopped) return;
    this.attempt += 1;
    const delay = Math.min(RECONNECT_MAX_DELAY_MS, 1000 * 2 ** Math.min(this.attempt, 5));
    this.onState('reconnecting', `retry in ${Math.round(delay / 1000)}s`);
    setTimeout(() => this.connect(), delay);
  }

  sendJson(payload) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(payload));
    }
  }

  sendBinary(buffer) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(buffer);
    } else {
      pushRingBuffer(buffer);
    }
  }

  stop() {
    this.stopped = true;
    if (this.ws) {
      try {
        this.ws.close();
      } catch {
        /* noop */
      }
      this.ws = null;
    }
    this.onState('idle');
  }
}

function sendCues() {
  if (pendingCues && settings.videoId && socket && socket.ws && socket.ws.readyState === WebSocket.OPEN) {
    socket.ws.send(JSON.stringify({ type: 'captions', videoId: settings.videoId, cues: pendingCues }));
  }
}

function buildHelloConfig(cfg) {
  return {
    sourceLanguage: cfg.sourceLanguage || 'en',
    targetLanguage: cfg.targetLanguage || 'fa',
    mode: cfg.mode === 'captions' ? 'captions' : 'audio',
    // With browser-fetched cues the backend must not fetch captions itself.
    videoId: pendingCues ? undefined : cfg.videoId || undefined,
    transcriptionProvider: cfg.transcriptionProvider || 'airouter',
    translationProvider: cfg.translationProvider || 'airouter',
    demo: Boolean(cfg.demoMode),
    demoInterval: cfg.demoMode ? 5 : undefined,
  };
}

function pushRingBuffer(buffer) {
  const seconds = buffer.byteLength / 2 / 16000;
  ringBuffer.push(buffer);
  ringSeconds += seconds;
  while (ringSeconds > RING_BUFFER_MAX_SECONDS && ringBuffer.length > 0) {
    const dropped = ringBuffer.shift();
    ringSeconds -= dropped.byteLength / 2 / 16000;
  }
}

function flushRingBuffer() {
  for (const buffer of ringBuffer.splice(0, ringBuffer.length)) {
    if (socket && socket.ws && socket.ws.readyState === WebSocket.OPEN) {
      socket.ws.send(buffer);
    }
  }
  ringSeconds = 0;
}

/* ---------------------------------------------------------------- handlers */

async function handleStart(message) {
  // A second Start must never leave the first socket alive (it would keep
  // reconnecting and translate the same video twice).
  if (socket) {
    socket.stop();
    socket = null;
  }
  if (capturer) {
    try {
      await capturer.stop();
    } catch {
      /* ignore */
    }
    capturer = null;
  }
  stopped = false;
  settings = { ...(message.settings || {}), videoId: message.videoId };
  pendingCues = Array.isArray(message.cues) && message.cues.length ? message.cues : null;
  ringBuffer = [];
  ringSeconds = 0;

  socket = new SubtitleSocket(settings.backendUrl || 'ws://localhost:8765/ws', {
    onEvent: forwardSubtitle,
    onState: (state, detail) => reportStatus(state, detail),
  });
  socket.connect();

  if (settings.mode === 'captions') {
    // Caption mode: no audio capture, the backend translates YouTube captions.
    return { ok: true };
  }

  capturer = new TabAudioCapturer({
    onChunk: (buffer) => socket && socket.sendBinary(buffer),
    onState: (state) => {
      if (state === 'ready') reportStatus('capturing', 'tab audio captured');
    },
  });

  try {
    await capturer.start(message.streamId);
    reportStatus('capturing', 'audio flowing');
  } catch (err) {
    reportStatus('error', String(err && err.message));
    await handleStop();
    return { ok: false, error: String((err && err.message) || err) };
  }
  return { ok: true };
}

async function handleStop() {
  stopped = true;
  if (socket) {
    socket.stop();
    socket = null;
  }
  if (capturer) {
    await capturer.stop();
    capturer = null;
  }
  ringBuffer = [];
  ringSeconds = 0;
  reportStatus('idle');
  return { ok: true };
}

function handleTiming(message) {
  lastTiming = {
    videoTime: typeof message.videoTime === 'number' ? message.videoTime : null,
    rate: typeof message.rate === 'number' && message.rate > 0 ? message.rate : 1,
    playing: Boolean(message.playing),
  };
  if (socket) {
    socket.sendJson({
      type: 'timing',
      videoTime: lastTiming.videoTime ?? 0,
      rate: lastTiming.rate,
      playing: lastTiming.playing,
    });
  }
}

function handleVideoEvent(message) {
  if (!socket) return;
  socket.sendJson({
    type: 'video-event',
    event: message.event,
    videoTime: typeof message.videoTime === 'number' ? message.videoTime : 0,
    rate: typeof message.rate === 'number' && message.rate > 0 ? message.rate : 1,
  });
}

/* -------------------------------------------------------------- messaging */

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || message.target !== 'offscreen') return undefined;
  (async () => {
    switch (message.type) {
      case 'START':
        sendResponse(await handleStart(message));
        break;
      case 'STOP':
        sendResponse(await handleStop());
        break;
      case 'TIMING':
        handleTiming(message);
        sendResponse({ ok: true });
        break;
      case 'VIDEO_EVENT':
        handleVideoEvent(message);
        sendResponse({ ok: true });
        break;
      case 'VIDEO_CHANGED':
        settings.videoId = message.videoId; // used by the hello after a reconnect
        pendingCues = Array.isArray(message.cues) && message.cues.length ? message.cues : null;
        if (socket) {
          if (pendingCues) sendCues();
          else socket.sendJson({ type: 'load-video', videoId: message.videoId });
        }
        sendResponse({ ok: true });
        break;
      default:
        sendResponse({ ok: false, error: `unknown type ${message.type}` });
    }
  })();
  return true; // async response
});

reportStatus('ready', 'offscreen document loaded');
