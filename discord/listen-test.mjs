// Producer: Discord listening test.
//
// Joins the voice channel you are in and shows who is talking. That is all.
// It proves three things before anything is built on top:
//   1. Windows lets the decryption part load (Smart App Control).
//   2. Each person's audio arrives separately, and bots are ignored.
//   3. How much processor it uses.
//
// Audio is decoded in memory and thrown away at once. Nothing is recorded,
// turned into text, saved, or sent anywhere. This script never plays sound.

import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..");
const RESULT_FILE = join(ROOT, "data", "discord-test-result.txt");
const WASM_PACKAGE = "@snazzah/davey-wasm32-wasi@0.2.3";
const RUN_SECONDS = 5 * 60;
const SELF_TEST_ONLY = process.argv.includes("--selftest");
const require = createRequire(import.meta.url);

const report = { lines: [] };
function note(key, value) {
  report[key] = value;
}
function say(text = "") {
  console.log(text);
}
function saveReport(extra = []) {
  // No names, ids or tokens go in this file: people are "Speaker 1", "Speaker 2"…
  const lines = [
    "Producer Discord listening test",
    `Node: ${process.version}  System: ${process.platform} ${process.arch}`,
    `Decryption part: ${report.decryption ?? "not tested"}`,
    ...(report.nativeError ? [`Why the normal one did not load: ${report.nativeError}`] : []),
    `Sound decoder: ${report.opus ?? "not tested"}`,
    `Connected to Discord: ${report.login ?? "not tried"}`,
    `Joined voice: ${report.joined ?? "not tried"}`,
    ...extra,
    ...report.lines,
  ];
  try {
    mkdirSync(dirname(RESULT_FILE), { recursive: true });
    writeFileSync(RESULT_FILE, lines.join("\r\n") + "\r\n", "utf8");
  } catch {
    /* the screen still shows everything */
  }
}
function stop(message) {
  say();
  say("  " + message);
  report.lines.push("Stopped: " + message);
  saveReport();
  say();
  say(`  A summary was saved to data\\discord-test-result.txt`);
  process.exit(1);
}

// ---- 1. Can the decryption part load? --------------------------------------

// The normal version is a small Windows program file that isn't code-signed,
// which is exactly what Smart App Control may refuse. It is loaded directly
// here, because the library would otherwise quietly switch to the fallback.
const NATIVE_PACKAGE =
  process.platform === "win32" ? `@snazzah/davey-win32-${process.arch}-msvc` : `@snazzah/davey-${process.platform}-${process.arch}-gnu`;

function tryLoad(forceWasm) {
  const env = { ...process.env };
  if (forceWasm) env.NAPI_RS_FORCE_WASI = "true";
  else delete env.NAPI_RS_FORCE_WASI;
  const code =
    (forceWasm ? "" : `require('${NATIVE_PACKAGE}');`) +
    "const d=require('@snazzah/davey');" +
    "const s=new d.DAVESession(d.DAVE_PROTOCOL_VERSION,'1','2');" +
    "if(!s.getSerializedKeyPackage().length)throw new Error('no key');" +
    "process.stdout.write('OK')";
  const run = spawnSync(process.execPath, ["-e", code], { cwd: HERE, env, encoding: "utf8", timeout: 60_000 });
  if (run.status === 0 && run.stdout.includes("OK")) return null;
  const text = String(run.stderr || run.error || "unknown problem");
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  const line = lines.find((l) => /blocked|policy|denied|not a valid|cannot|ERR_/i.test(l)) || lines.find((l) => /Error:/.test(l)) || lines[0] || "unknown problem";
  return line.replace(/[A-Z]:\\[^\s'"]*\\node_modules/gi, "…\\node_modules").slice(0, 300);
}

function installWasm() {
  say("  Fetching the fallback version (a few seconds)…");
  const run = spawnSync(`npm install --no-save --force --no-audit --no-fund ${WASM_PACKAGE}`, {
    cwd: HERE,
    shell: true, // npm is a .cmd file on Windows
    encoding: "utf8",
    timeout: 180_000,
  });
  return run.status === 0;
}

function chooseDecryption() {
  say("Step 1 of 3: checking that Windows lets the decryption part load…");
  const nativeError = tryLoad(false);
  if (!nativeError) {
    note("decryption", "normal version loaded fine");
    say("  OK: the normal version loaded.");
    return;
  }
  note("nativeError", nativeError);
  say("  The normal version did not load (most likely Smart App Control). Trying the fallback…");
  let wasmError = tryLoad(true);
  if (wasmError && installWasm()) wasmError = tryLoad(true);
  if (wasmError) {
    note("decryption", "NEITHER version loaded. Fallback error: " + wasmError);
    stop("Neither version of the decryption part would load. Send me the summary file and I'll work out another route.");
  }
  process.env.NAPI_RS_FORCE_WASI = "true";
  note("decryption", "normal version BLOCKED, fallback (WebAssembly) version loaded");
  say("  OK: the fallback version loaded. Nothing needs changing in Windows.");
}

// ---- 2. Can sound be decoded? ----------------------------------------------

async function checkOpus() {
  const loudness = await import("./loudness.mjs");
  await loudness.warmUp();
  // Three decoders taking turns on real sound packets: the case the old decoder failed.
  const voices = JSON.parse(readFileSync(join(HERE, "test-packets.json"), "utf8")).voices;
  const meters = [];
  for (let i = 0; i < 3; i++) {
    meters.push(loudness.createMeter());
    await meters[i].ready;
  }
  const started = performance.now();
  let decoded = 0;
  let failed = 0;
  for (let turn = 0; turn < 12; turn++) {
    for (let i = 0; i < 25; i++) {
      const level = meters[turn % 3].measure(Buffer.from(voices[turn % 3][turn + i], "base64"));
      if (level === null) failed++;
      else decoded++;
    }
  }
  const perPacket = (performance.now() - started) / (decoded + failed);
  meters.forEach((meter) => meter.free());
  if (failed) note("opus", `PROBLEM: ${failed} of ${decoded + failed} test packets would not decode with three decoders`);
  else note("opus", `works (${perPacket.toFixed(2)} ms per 20 ms of sound, three decoders taking turns, none failed)`);
  return loudness;
}

// ---- helpers ----------------------------------------------------------------

function readToken() {
  if (process.env.DISCORD_BOT_TOKEN) return process.env.DISCORD_BOT_TOKEN.trim();
  const envFile = join(ROOT, ".env");
  if (!existsSync(envFile)) return "";
  for (const line of readFileSync(envFile, "utf8").split(/\r?\n/)) {
    const match = /^\s*DISCORD_BOT_TOKEN\s*=\s*(.*)$/.exec(line);
    if (match) return match[1].trim().replace(/^["']|["']$/g, "");
  }
  return "";
}

function nodeIsNewEnough() {
  const [major, minor] = process.versions.node.split(".").map(Number);
  return major > 24 || (major === 24 && minor >= 17);
}

// ---- main ---------------------------------------------------------------------

async function main() {
  say();
  say("PRODUCER: Discord listening test");
  say("Nothing is recorded, turned into text, or sent anywhere.");
  say();
  if (!nodeIsNewEnough()) {
    stop(`This needs Node.js 24.17 or newer and you have ${process.version}. Install the current LTS from https://nodejs.org and run this again.`);
  }
  chooseDecryption();
  const loudness = await checkOpus();
  if (SELF_TEST_ONLY) {
    saveReport();
    say("  Self test finished. " + report.opus);
    return;
  }

  const token = readToken();
  if (!token) {
    stop("No Discord bot token saved yet. Paste it into the Producer control panel (Settings and updates → Discord bot token), then run this again.");
  }

  say("Step 2 of 3: signing the bot in to Discord…");
  const { Client, GatewayIntentBits, Events } = await import("discord.js");
  const voice = await import("@discordjs/voice");
  // Only what is needed: which servers the bot is in, and who is in which voice channel.
  const client = new Client({ intents: [GatewayIntentBits.Guilds, GatewayIntentBits.GuildVoiceStates] });

  try {
    await client.login(token);
    await new Promise((resolve) => (client.isReady() ? resolve() : client.once(Events.ClientReady, resolve)));
  } catch (err) {
    note("login", "FAILED: " + String(err?.code || err?.message || err).slice(0, 120));
    if (err?.code !== "TokenInvalid") {
      stop("Couldn't reach Discord. Check your internet connection and try again.");
    }
    stop("Discord did not accept the bot token. In the Discord developer portal, open your application → Bot → Reset Token, save the new one in the control panel, and try again.");
  }
  note("login", "yes");
  say(`  OK: signed in as ${client.user.tag}.`);
  if (client.guilds.cache.size === 0) {
    stop("The bot isn't in any server yet. Use the invite link from the setup steps to add it to your server, then run this again.");
  }

  // Find a voice channel with a real person in it; otherwise wait for one.
  function occupiedChannel() {
    for (const guild of client.guilds.cache.values()) {
      for (const state of guild.voiceStates.cache.values()) {
        if (state.channel && state.member && !state.member.user.bot) return state.channel;
      }
    }
    return null;
  }
  let channel = occupiedChannel();
  if (!channel) {
    say("  Waiting for you to join a voice channel in your server…");
    channel = await new Promise((resolve) => {
      const onUpdate = () => {
        const found = occupiedChannel();
        if (found) {
          client.off(Events.VoiceStateUpdate, onUpdate);
          resolve(found);
        }
      };
      client.on(Events.VoiceStateUpdate, onUpdate);
    });
  }

  say(`Step 3 of 3: joining “${channel.name}”…`);
  const peopleAtJoin = channel.members.filter((m) => !m.user.bot).size;
  const debug = { decryptFailures: 0, transitions: 0, reinitialised: 0, other: [] };
  const connection = voice.joinVoiceChannel({
    channelId: channel.id,
    guildId: channel.guild.id,
    adapterCreator: channel.guild.voiceAdapterCreator,
    selfDeaf: false, // it has to hear
    selfMute: true, // it never speaks or plays anything
    debug: true,
  });
  connection.on("debug", (message) => {
    const text = String(message);
    if (/Failed to decrypt/i.test(text)) debug.decryptFailures++;
    else if (/Transition executed/i.test(text)) debug.transitions++;
    else if (/reinitial/i.test(text)) debug.reinitialised++;
    else if (/errored|Failed to (prepare|execute)/i.test(text) && debug.other.length < 8) {
      debug.other.push(text.replace(/\d{15,}/g, "<id>").slice(0, 160));
    }
  });
  try {
    await voice.entersState(connection, voice.VoiceConnectionStatus.Ready, 30_000);
  } catch {
    note("joined", `FAILED (stuck at "${connection.state.status}")`);
    connection.destroy();
    client.destroy();
    stop("Signed in, but couldn't join the voice channel within 30 seconds. Check the bot has the Connect and View Channel permissions there, and that a firewall isn't blocking Node.js.");
  }
  note("joined", `yes (${peopleAtJoin} ${peopleAtJoin === 1 ? "person" : "people"} already in the call when it joined)`);
  say("  OK: in the call. Take turns talking. This runs for 5 minutes; press Ctrl+C to finish early.");
  say();

  // ---- listening ------------------------------------------------------------
  // Clues about packets that would not decode: sizes, the first two bytes (a
  // format marker, not sound) and where in a turn they came. No audio is kept.
  const clues = { bad: new Map(), good: new Map() };
  function clue(kind, key) {
    clues[kind].set(key, (clues[kind].get(key) || 0) + 1);
  }
  function describe(kind, stats, opus, error) {
    const size = opus.length <= 3 ? `${opus.length} bytes` : opus.length < 20 ? "4-19 bytes" : opus.length < 120 ? "20-119 bytes" : "120+ bytes";
    clue(kind, "size " + size);
    clue(kind, "starts " + opus.subarray(0, 2).toString("hex"));
    clue(kind, stats.inTurn < 5 ? "packet 1-5 of a turn" : stats.inTurn < 25 ? "packet 6-25 of a turn" : "later in a turn");
    const gap = performance.now() - stats.lastPacketAt;
    clue(kind, gap < 45 ? "right after the previous packet" : gap < 300 ? "after a short gap" : "after a long gap");
    if (error) clue(kind, "error: " + String(error.message || error).slice(0, 60));
  }
  function top(kind) {
    return [...clues[kind].entries()].sort((a, b) => b[1] - a[1]).slice(0, 14).map(([key, count]) => `${key} ×${count}`).join("; ");
  }

  const speakers = new Map(); // user id -> stats
  const ignoredBots = new Set();
  let nextNumber = 1;

  async function nameOf(userId) {
    const cached = channel.guild.members.cache.get(userId);
    if (cached) return cached;
    try {
      return await channel.guild.members.fetch(userId);
    } catch {
      return null;
    }
  }

  async function listenTo(userId) {
    if (speakers.has(userId) || ignoredBots.has(userId)) return;
    speakers.set(userId, null); // placeholder while the name is looked up
    const member = await nameOf(userId);
    if (member?.user.bot) {
      speakers.delete(userId);
      ignoredBots.add(userId);
      say(`  (ignoring a bot: ${member.displayName})`);
      return;
    }
    const stats = {
      label: `Speaker ${nextNumber++}`,
      name: member?.displayName ?? "someone",
      packets: 0,
      badPackets: 0,
      decodeMs: 0,
      loudest: 0,
      turns: 0,
      inTurn: 0,
      lastPacketAt: 0,
      meter: loudness.createMeter(),
    };
    speakers.set(userId, stats);
    const stream = connection.receiver.subscribe(userId, { end: { behavior: voice.EndBehaviorType.Manual } });
    stream.on("data", (chunk) => {
      const opus = Buffer.isBuffer(chunk) ? chunk : chunk?.payload;
      if (!opus || opus.length < 3) return;
      const started = performance.now();
      const level = stats.meter.measure(opus); // decoded, measured, then dropped
      if (level === null) {
        stats.badPackets++;
        describe("bad", stats, opus, new Error("would not decode"));
      } else {
        stats.loudest = Math.max(stats.loudest, level);
        stats.packets++;
        if (stats.packets % 10 === 0) describe("good", stats, opus);
      }
      stats.inTurn++;
      stats.lastPacketAt = performance.now();
      stats.decodeMs += performance.now() - started;
    });
    stream.on("error", () => stats.badPackets++);
  }

  connection.receiver.speaking.on("start", async (userId) => {
    await listenTo(userId);
    const stats = speakers.get(userId);
    if (stats) {
      stats.turns++;
      stats.inTurn = 0;
      say(`  ● ${stats.name} is talking`);
    }
  });

  const startedAt = Date.now();
  let lastCpu = process.cpuUsage();
  let lastTick = performance.now();
  let peakCpu = 0;
  let disconnects = 0;
  connection.on(voice.VoiceConnectionStatus.Disconnected, () => disconnects++);

  function summary(final = false) {
    const now = performance.now();
    const cpu = process.cpuUsage(lastCpu);
    const percent = ((cpu.user + cpu.system) / 1000 / (now - lastTick)) * 100; // of one processor thread
    lastCpu = process.cpuUsage();
    lastTick = now;
    peakCpu = Math.max(peakCpu, percent);
    const heard = [...speakers.values()].filter(Boolean);
    report.lines = [
      `Ran for ${Math.round((Date.now() - startedAt) / 1000)} seconds`,
      `People heard separately: ${heard.length}   Bots ignored: ${ignoredBots.size}`,
      ...heard.map(
        (s) =>
          `${s.label}: ${(s.packets * 0.02).toFixed(1)} s of sound in ${s.turns} turns, ${s.badPackets} bad packets, loudest ${(s.loudest * 100).toFixed(0)}%, decoding ${(s.decodeMs / Math.max(1, s.packets)).toFixed(2)} ms per packet`
      ),
      `Decryption failures: ${debug.decryptFailures}   key changes handled: ${debug.transitions}   restarts of the encryption session: ${debug.reinitialised}   dropped connections: ${disconnects}`,
      ...debug.other.map((line) => "Note: " + line),
      `Bad packet clues: ${top("bad") || "none"}`,
      `Good packet clues (1 in 10 sampled): ${top("good") || "none"}`,
      `Processor use: ${percent.toFixed(1)}% of one thread just now, ${peakCpu.toFixed(1)}% at most (your PC has 16 threads)`,
      `Memory: ${(process.memoryUsage.rss() / 1e6).toFixed(0)} MB`,
    ];
    saveReport();
    if (final) {
      say();
      for (const line of report.lines) say("  " + line);
    } else {
      say(`  … ${heard.length} heard, ${ignoredBots.size} bots ignored, ${debug.decryptFailures} decryption failures, ${percent.toFixed(1)}% of one processor thread`);
    }
  }
  const ticker = setInterval(summary, 10_000);

  let finishing = false;
  async function finish() {
    if (finishing) return;
    finishing = true;
    clearInterval(ticker);
    summary(true);
    try {
      connection.destroy();
      await client.destroy();
    } catch {
      /* leaving anyway */
    }
    say();
    say("  Done. The bot has left the call.");
    say("  The summary is in data\\discord-test-result.txt (no names in it). Paste it to me.");
    process.exit(0);
  }
  process.on("SIGINT", finish);
  setTimeout(finish, RUN_SECONDS * 1000);
}

main().catch((err) => {
  report.lines.push("Unexpected error: " + String(err?.stack || err).replace(/\d{15,}/g, "<id>").slice(0, 600));
  stop("Something unexpected went wrong. Send me the summary file.");
});
