/**
 * YouTube AI Translator — AudioWorklet processor.
 *
 * Collects Float32 samples from the tab-audio MediaStream and posts them
 * to the main thread of the offscreen document in fixed-size buffers.
 * Resampling to 16 kHz happens on the main thread (audio-capture.js).
 */

class ChunkCollector extends AudioWorkletProcessor {
  constructor() {
    super();
    // ~4096 samples ≈ 85 ms at 48 kHz
    this._target = 4096;
    this._buffer = new Float32Array(this._target);
    this._offset = 0;

    this.port.onmessage = (event) => {
      if (event.data && event.data.type === 'reset') {
        this._offset = 0;
      }
    };
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0) return true;
    const channel = input[0];
    if (!channel) return true;

    let index = 0;
    while (index < channel.length) {
      const space = this._target - this._offset;
      const take = Math.min(space, channel.length - index);
      this._buffer.set(channel.subarray(index, index + take), this._offset);
      this._offset += take;
      index += take;

      if (this._offset >= this._target) {
        const out = new Float32Array(this._buffer);
        this.port.postMessage(out, [out.buffer]);
        this._offset = 0;
      }
    }
    return true;
  }
}

registerProcessor('chunk-collector', ChunkCollector);
