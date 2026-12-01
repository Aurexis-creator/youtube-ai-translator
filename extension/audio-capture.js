/**
 * YouTube AI Translator — tab audio capture (offscreen document module).
 *
 * Consumes the tabCapture stream id inside the offscreen document:
 *   1. getUserMedia with chromeMediaSource 'tab' obtains the MediaStream,
 *   2. the stream is connected to AudioContext.destination so the user
 *      keeps hearing the original audio while we process a copy,
 *   3. an AudioWorklet collects Float32 samples, which are resampled to
 *      16 kHz mono PCM16 and delivered as ~200 ms frames.
 */

export const TARGET_SAMPLE_RATE = 16000;
export const FRAME_SAMPLES = 3200; // 200 ms @ 16 kHz

/** Linear-interpolation resampler (tab audio is typically 44.1/48 kHz). */
export function resampleTo16k(float32, sourceRate) {
  if (sourceRate === TARGET_SAMPLE_RATE) return float32;
  const ratio = sourceRate / TARGET_SAMPLE_RATE;
  const outLength = Math.max(1, Math.floor(float32.length / ratio));
  const out = new Float32Array(outLength);
  let pos = 0;
  for (let i = 0; i < outLength; i += 1) {
    const idx = pos;
    const frac = pos - idx;
    const a = float32[Math.min(idx, float32.length - 1)];
    const b = float32[Math.min(idx + 1, float32.length - 1)];
    out[i] = a + (b - a) * frac;
    pos += ratio;
  }
  return out;
}

/** Convert float samples [-1, 1] to little-endian PCM16 bytes. */
export function float32ToPcm16(float32) {
  const out = new Int16Array(float32.length);
  for (let i = 0; i < float32.length; i += 1) {
    const s = Math.max(-1, Math.min(1, float32[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out.buffer;
}

export class TabAudioCapturer {
  constructor({ onChunk, onState }) {
    this.onChunk = onChunk;
    this.onState = onState;
    this.stream = null;
    this.context = null;
    this.node = null;
    this.source = null;
    // pending 16 kHz PCM16 samples awaiting a full frame
    this._pending = new Uint8Array(0);
  }

  async start(streamId) {
    if (!streamId) throw new Error('No tab capture stream id provided.');
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error('getUserMedia unavailable in this context.');
    }

    this.onState && this.onState('capturing');
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        mandatory: {
          chromeMediaSource: 'tab',
          chromeMediaSourceId: streamId,
        },
      },
      video: false,
    });

    this.context = new AudioContext();
    await this.context.audioWorklet.addModule(chrome.runtime.getURL('audio-worklet.js'));

    this.source = this.context.createMediaStreamSource(this.stream);

    // Keep the original audio audible: tab capture silences the tab, so we
    // play the captured stream back through the offscreen AudioContext.
    this.source.connect(this.context.destination);

    this.node = new AudioWorkletNode(this.context, 'chunk-collector', {
      numberOfInputs: 1,
      numberOfOutputs: 0,
    });
    this.node.port.onmessage = (event) => this._handleFloat32(event.data);
    this.source.connect(this.node);

    if (this.context.state === 'suspended') {
      await this.context.resume();
    }
    this.onState && this.onState('ready');
    return true;
  }

  _handleFloat32(samples) {
    const pcm16 = new Uint8Array(float32ToPcm16(resampleTo16k(samples, this.context.sampleRate)));
    const merged = new Uint8Array(this._pending.length + pcm16.length);
    merged.set(this._pending, 0);
    merged.set(pcm16, this._pending.length);
    this._pending = merged;

    const frameBytes = FRAME_SAMPLES * 2;
    while (this._pending.length >= frameBytes) {
      const frame = this._pending.slice(0, frameBytes);
      this._pending = this._pending.slice(frameBytes);
      this.onChunk && this.onChunk(frame.buffer);
    }
  }

  async stop() {
    try {
      if (this.node) this.node.port.onmessage = null;
      if (this.source) this.source.disconnect();
      if (this.stream) this.stream.getTracks().forEach((track) => track.stop());
      if (this.context && this.context.state !== 'closed') await this.context.close();
    } finally {
      this.node = null;
      this.source = null;
      this.stream = null;
      this.context = null;
      this.onState && this.onState('stopped');
    }
  }
}
