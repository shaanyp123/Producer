// Producer's Discord helper. Producer starts this itself; you never run it by hand.
//
// It sits in your voice call and tells Producer, on this PC only, who is in
// the call and how loud each person is right now. That is all it does.
//
// - It only reports. It cannot give Producer commands: Producer reads its
//   lines as numbers and names for the widgets, and nothing else.
// - Audio is decoded in memory to measure loudness and dropped at once.
//   Nothing is recorded, saved or sent anywhere off this PC.
// - Only if you switch on "turn speech in the call into text": each person's
//   sentences are handed to Producer, on this PC, which turns them into text
//   for your trackers and then drops the sound. People you leave out, and bots,
//   are never handed over.
// - It joins muted and never plays any sound.
// - The bot token comes from Producer through a private setting, never the
//   command line, and is never printed.

import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const TOKEN = (process.env.DISCORD_BOT_TOKEN || "").trim();
delete process.env.DISCORD_BOT_TOKEN;

function send(message) {
  process.stdout.write(JSON.stringify(message) + "\n");
}
function status(state, message = "", extra = {}) {
  send({ t: "status", state, message, ...extra });
}
function quit(state, message) {
  status(state, message);
  setTimeout(() => process.exit(state === "stopped" ? 0 : 1), 100);
}

// If Windows refuses the normal decryption part, use the fallback version.
function chooseDecryption() {
  const native =
    process.platform === "win32" ? `@snazzah/davey-win32-${process.arch}-msvc` : `@snazzah/davey-${process.platform}-${process.arch}-gnu`;
  const probe = spawnSync(process.execPath, ["-e", `require('${native}')`], { cwd: HERE, timeout: 60_000 });
  if (probe.status !== 0) process.env.NAPI_RS_FORCE_WASI = "true";
}

async function main() {
  const [major, minor] = process.versions.node.split(".").map(Number);
  if (major < 24 || (major === 24 && minor < 17)) {
    return quit("error", `Node.js ${process.version} is too old. Install the current LTS from nodejs.org.`);
  }
  if (!TOKEN) return quit("error", "No Discord bot token saved yet.");
  status("starting");
  chooseDecryption();

  let loudness, discord, voice;
  try {
    loudness = await import("./loudness.mjs");
    await loudness.warmUp();
    discord = await import("discord.js");
    voice = await import("@discordjs/voice");
  } catch {
    return quit("error", "The Discord helper's parts aren't installed. Close Producer and run start.bat again with internet.");
  }
  const { Client, GatewayIntentBits, Events } = discord;
  const client = new Client({ intents: [GatewayIntentBits.Guilds, GatewayIntentBits.GuildVoiceStates] });

  let connection = null;
  let channel = null;
  const listeners = new Map(); // user id -> { stream, meter, peak, packets, failed }
  const health = { packets: 0, failed: 0 }; // since the helper started: sound packets seen, and those that would not decode
  const toText = { on: false, skip: new Set() }; // set by Producer: whether speech is turned into text, and who is left out

  function humansIn(ch) {
    return ch.members.filter((member) => !member.user.bot).size;
  }

  // The voice channel with the most real people in it, across the bot's servers.
  function busiestChannel() {
    let best = null;
    for (const guild of client.guilds.cache.values()) {
      for (const ch of guild.channels.cache.values()) {
        if (!ch.isVoiceBased?.()) continue;
        const count = humansIn(ch);
        if (count > 0 && (!best || count > humansIn(best))) best = ch;
      }
    }
    return best;
  }

  function reportMembers() {
    if (!channel) return send({ t: "members", members: [] });
    send({
      t: "members",
      members: channel.members
        .filter((member) => member.id !== client.user.id)
        .map((member) => ({ id: member.id, name: member.displayName.slice(0, 40), bot: member.user.bot })),
    });
  }

  function stopListening(userId) {
    const entry = listeners.get(userId);
    if (!entry) return;
    listeners.delete(userId);
    try {
      entry.stream.destroy();
      entry.meter?.free();
    } catch {
      /* already gone */
    }
  }

  function listenTo(userId) {
    if (listeners.has(userId) || !connection) return;
    const member = channel?.guild.members.cache.get(userId);
    const isBot = Boolean(member?.user.bot);
    // A bot's sound (the soundboard) is never decoded: only "it is playing" is noted.
    const entry = { meter: isBot ? null : loudness.createMeter(), peak: 0, packets: 0, failed: 0, sentences: isBot ? null : loudness.createSentences() };
    entry.stream = connection.receiver.subscribe(userId, { end: { behavior: voice.EndBehaviorType.Manual } });
    entry.stream.on("data", (chunk) => {
      const opus = Buffer.isBuffer(chunk) ? chunk : chunk?.payload;
      if (!opus) return;
      entry.packets++;
      if (opus.length <= 3) return; // Discord's "silence" marker
      if (!entry.meter) {
        entry.peak = 1;
        return;
      }
      health.packets++;
      const heard = entry.meter.hear(opus); // measured, then dropped
      if (heard === null) {
        entry.failed++;
        health.failed++;
        return;
      }
      entry.peak = Math.max(entry.peak, heard.level);
      if (toText.on && !toText.skip.has(userId)) {
        const sentence = entry.sentences.add(heard.samples, Date.now());
        if (sentence) send({ t: "speech", u: userId, ...sentence });
      }
    });
    entry.stream.on("error", () => {});
    listeners.set(userId, entry);
  }

  // Ten times a second: how loud each person has been since the last report.
  setInterval(() => {
    const levels = {};
    for (const [userId, entry] of listeners) {
      // If most of someone's sound couldn't be measured, still show them as talking
      // instead of going dark. One odd packet no longer counts as speech.
      if (entry.failed && entry.failed * 2 >= entry.packets) entry.peak = Math.max(entry.peak, 0.5);
      if (entry.packets) levels[userId] = Math.round(entry.peak * 1000) / 1000;
      entry.peak = 0;
      entry.packets = 0;
      entry.failed = 0;
      // Someone has stopped talking: hand their finished sentence to Producer.
      const sentence = entry.sentences?.finished(Date.now());
      if (sentence && toText.on && !toText.skip.has(userId)) send({ t: "speech", u: userId, ...sentence });
    }
    if (Object.keys(levels).length) send({ t: "levels", l: levels });
  }, 100);

  // Every few seconds: how the listening itself is going, so a problem shows up in Producer.
  setInterval(() => {
    if (health.packets) send({ t: "health", packets: health.packets, failed: health.failed });
  }, 5000);

  function leave() {
    for (const userId of [...listeners.keys()]) stopListening(userId);
    try {
      connection?.destroy();
    } catch {
      /* already gone */
    }
    connection = null;
    channel = null;
    reportMembers();
  }

  let joining = false;
  async function follow() {
    if (joining) return;
    const target = busiestChannel();
    if (channel && target && target.id === channel.id) return reportMembers();
    if (channel && humansIn(channel) > 0) return reportMembers(); // stay where people still are
    if (channel) leave();
    if (!target) return status("waiting", "Waiting for you to join a voice channel.");
    joining = true;
    status("joining", "", { channel: target.name });
    const joined = voice.joinVoiceChannel({
      channelId: target.id,
      guildId: target.guild.id,
      adapterCreator: target.guild.voiceAdapterCreator,
      selfDeaf: false, // it has to hear
      selfMute: true, // it never speaks or plays anything
    });
    try {
      await voice.entersState(joined, voice.VoiceConnectionStatus.Ready, 30_000);
    } catch {
      joined.destroy();
      joining = false;
      status("waiting", `Couldn't join “${target.name}”. Check the bot has View Channel and Connect there.`);
      return;
    }
    connection = joined;
    channel = target;
    joining = false;
    joined.receiver.speaking.on("start", (userId) => listenTo(userId));
    joined.on(voice.VoiceConnectionStatus.Disconnected, async () => {
      try {
        // Moved channels or a brief network blip: give it a few seconds to come back.
        await Promise.race([
          voice.entersState(joined, voice.VoiceConnectionStatus.Signalling, 5_000),
          voice.entersState(joined, voice.VoiceConnectionStatus.Connecting, 5_000),
        ]);
      } catch {
        if (connection === joined) {
          leave();
          follow();
        }
      }
    });
    status("joined", "", { channel: target.name });
    reportMembers();
  }

  client.on(Events.VoiceStateUpdate, (before, after) => {
    if (before.channelId !== after.channelId && before.id !== client.user?.id) stopListening(before.id);
    follow();
  });

  try {
    await client.login(TOKEN);
    await new Promise((resolve) => (client.isReady() ? resolve() : client.once(Events.ClientReady, resolve)));
  } catch (err) {
    return quit(
      "error",
      err?.code === "TokenInvalid"
        ? "Discord did not accept the bot token. Reset it on the Discord developer page and save the new one."
        : "Couldn't reach Discord. Check your internet connection."
    );
  }
  if (client.guilds.cache.size === 0) {
    return quit("error", "The bot isn't in any server yet. Ask the server's owner to add it with the invite link.");
  }
  status("waiting", "Waiting for you to join a voice channel.");
  follow();

  async function shutdown() {
    leave();
    try {
      await client.destroy();
    } catch {
      /* leaving anyway */
    }
    quit("stopped", "");
  }
  // Producer closing (or asking it to stop) ends the helper, so it never lingers in the call.
  let typed = "";
  process.stdin.on("data", (data) => {
    typed += String(data);
    const lines = typed.split("\n");
    typed = lines.pop();
    for (const line of lines) {
      if (line.trim() === "stop") return shutdown();
      try {
        // Producer saying whether speech is to be turned into text, and who is left out.
        const order = JSON.parse(line);
        if (typeof order.transcribe === "boolean") {
          toText.on = order.transcribe;
          toText.skip = new Set(Array.isArray(order.skip) ? order.skip.map(String) : []);
          if (!toText.on) for (const entry of listeners.values()) entry.sentences?.clear();
          for (const userId of toText.skip) listeners.get(userId)?.sentences?.clear();
        }
      } catch {
        /* not something for the helper */
      }
    }
  });
  process.stdin.on("end", shutdown);
  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);
}

main().catch(() => quit("error", "The Discord helper stopped unexpectedly."));
