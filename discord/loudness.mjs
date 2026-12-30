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
      return Math.min(1, peak);
    },
    free() {
      if (freed) return;
      freed = true;
      if (ready) decoder.free();
    },
  };
}
