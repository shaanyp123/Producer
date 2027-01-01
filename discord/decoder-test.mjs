// Proves the sound decoder copes with a full call: several people taking turns,
// with no packet failing to decode. Run by Producer's tests, or by hand:
//   node decoder-test.mjs
//
// The old decoder passed with one or two people and failed with three.

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { createMeter, warmUp } from "./loudness.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const voices = JSON.parse(readFileSync(join(HERE, "test-packets.json"), "utf8")).voices.map((packets) =>
  packets.map((text) => Buffer.from(text, "base64"))
);

async function call(people) {
  const meters = [];
  const good = Array(people).fill(0);
  const bad = Array(people).fill(0);
  const loudest = Array(people).fill(0);
  // People take turns of half a second each, the way a real call goes.
  for (let turn = 0; turn < people * 8; turn++) {
    const who = turn % people;
    if (!meters[who]) {
      meters[who] = createMeter();
      await meters[who].ready;
    }
    const packets = voices[who % voices.length];
    const start = (Math.floor(turn / people) * 15) % (packets.length - 25);
    for (let i = start; i < start + 25; i++) {
      const level = meters[who].measure(packets[i]);
      if (level === null) bad[who]++;
      else {
        good[who]++;
        loudest[who] = Math.max(loudest[who], level);
      }
    }
  }
  meters.forEach((meter) => meter.free());
  return { people, good, bad, loudest: loudest.map((level) => Math.round(level * 1000) / 1000) };
}

await warmUp();
const results = [];
for (const people of [1, 2, 3, 6]) results.push(await call(people));

const problems = [];
for (const result of results) {
  if (result.bad.some((count) => count > 0)) problems.push(`${result.people} people: ${result.bad} packets failed to decode`);
  if (result.good.some((count) => count === 0)) problems.push(`${result.people} people: someone had no packets decoded`);
}
const three = results.find((result) => result.people === 3);
// The three test voices are loud, medium and very quiet; the meter must tell them apart.
if (!(three.loudest[0] > 0.1 && three.loudest[1] > 0.03 && three.loudest[2] < 0.01)) {
  problems.push(`loudness looks wrong: ${three.loudest}`);
}
// A packet that isn't sound at all must be reported as undecodable, never crash the helper.
const meter = createMeter();
await meter.ready;
try {
  meter.measure(Buffer.alloc(0));
  meter.measure(Buffer.from([0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff]));
  if (meter.measure(voices[0][0]) === null) problems.push("a meter stopped working after a bad packet");
} catch (error) {
  problems.push(`a bad packet threw an error: ${error.message}`);
}
meter.free();

// Sentences: speech is collected until the person stops, and short noises are dropped.
{
  const { createSentences, SENTENCE_GAP_MS } = await import("./loudness.mjs");
  const talker = createMeter();
  await talker.ready;
  const sentences = createSentences();
  let now = 1000;
  let early = null;
  for (let i = 0; i < 60; i++) {
    early = early || sentences.add(talker.hear(voices[0][i]).samples, (now += 20));
  }
  if (early || sentences.finished(now + 100)) problems.push("a sentence ended while the person was still talking");
  const done = sentences.finished(now + SENTENCE_GAP_MS + 10);
  if (!done || Math.abs(done.ms - 1200) > 40) problems.push("a 1.2 second sentence came out as " + JSON.stringify(done && done.ms));
  else if (Buffer.from(done.pcm, "base64").length !== (done.ms * 16) * 2) problems.push("the sentence's sound is the wrong size");
  for (let i = 0; i < 5; i++) sentences.add(talker.hear(voices[0][i]).samples, (now += 20));
  if (sentences.finished(now + 5000) !== null) problems.push("a tenth of a second of noise was treated as a sentence");
  let cut = null;
  for (let i = 0; i < 760 && !cut; i++) cut = sentences.add(talker.hear(voices[0][i % 120]).samples, (now += 20));
  if (!cut || cut.ms < 14900 || cut.ms > 15100) problems.push("a long speech was not cut at fifteen seconds");
  talker.free();
}

console.log(JSON.stringify({ ok: problems.length === 0, problems, results }));
process.exit(problems.length ? 1 : 0);
