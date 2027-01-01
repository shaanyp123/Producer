// Measures how loud one person's Discord sound is, one packet at a time.
//
// Each person gets their own meter with its own decoder. The sound is decoded
// in memory, the loudest moment is read off, and the sound is dropped.
//
// Why this file exists: the decoder Producer used before ("opusscript")
// damaged its own memory once three people were being decoded at the same
// time, after which every packet failed. This one keeps each decoder fully
// separate. decoder-test.mjs proves it with three voices taking turns.

import { OpusDecoder } from "opus-decoder";

const SAMPLE_RATE = 16000; // enough to judge loudness, and what speech-to-text wants later

// Load the decoder once at start-up, so the first person to speak isn't kept waiting.
export async function warmUp() {
  const decoder = new OpusDecoder({ sampleRate: SAMPLE_RATE, channels: 1 });
  await decoder.ready;
  decoder.free();
}

export function createMeter() {
  const decoder = new OpusDecoder({ sampleRate: SAMPLE_RATE, channels: 1 });
  let ready = false;
  let freed = false;
  decoder.ready.then(
    () => {
      ready = true;
      if (freed) decoder.free();
    },
    () => {}
  );
  return {
    ready: decoder.ready,
    // The loudest moment in this packet from 0 (silent) to 1 (as loud as it goes),
    // or null if the packet could not be decoded.
    measure(packet) {
      const heard = this.hear(packet);
      return heard === null ? null : heard.level;
    },
    // The same, plus the sound itself (16,000 samples a second, one channel), for when
    // speech is being turned into text. The caller must copy the samples if it keeps them.
    hear(packet) {
      if (!ready || freed) return null;
      let result;
      try {
        result = decoder.decodeFrame(packet);
      } catch {
        return null;
      }
      if (!result || !result.samplesDecoded || (result.errors && result.errors.length)) return null;
      const samples = result.channelData[0];
      let peak = 0;
      for (let i = 0; i < samples.length; i += 4) {
        const size = Math.abs(samples[i]);
        if (size > peak) peak = size;
      }
      return { level: Math.min(1, peak), samples };
    },
    free() {
      if (freed) return;
      freed = true;
      if (ready) decoder.free();
    },
  };
}

// Collects one person's speech into sentences, for turning into text. Discord sends nothing
// while someone is quiet, so a gap in the packets is the end of what they were saying.
export const SENTENCE_GAP_MS = 650; // this long with nothing arriving ends the sentence
export const SENTENCE_MIN_MS = 400; // shorter than this is a cough or a click, not speech
export const SENTENCE_MAX_MS = 15000; // a long speech is cut into pieces this long

export function createSentences() {
  let chunks = [];
  let samples = 0;
  let lastAt = 0;
  function take() {
    const all = new Int16Array(samples);
    let at = 0;
    for (const chunk of chunks) {
      for (let i = 0; i < chunk.length; i++) {
        const value = Math.max(-1, Math.min(1, chunk[i]));
        all[at++] = value < 0 ? value * 32768 : value * 32767;
      }
    }
    const ms = Math.round(samples / 16);
    chunks = [];
    samples = 0;
    return ms >= SENTENCE_MIN_MS ? { ms, pcm: Buffer.from(all.buffer).toString("base64") } : null;
  }
  return {
    // Add the sound of one packet. Returns a finished sentence if this made it too long, else null.
    add(heard, now) {
      chunks.push(Float32Array.from(heard));
      samples += heard.length;
      lastAt = now;
      return samples >= SENTENCE_MAX_MS * 16 ? take() : null;
    },
    // Called regularly: a finished sentence if the person has stopped, else null.
    finished(now) {
      return samples && now - lastAt >= SENTENCE_GAP_MS ? take() : null;
    },
    clear() {
      chunks = [];
      samples = 0;
    },
  };
}
