# 03 — Discord voice receive, per-speaker audio, and bots that listen to calls

Researched 2026-12-30. About 60 projects considered. "Verified" means I opened the repository or package page (or read the published package source). Most GitHub pages did not show a last-commit date through the fetch tool, so those are marked "date not shown". Nothing in /home/user/Producer was changed.

## Headline finding: the undecodable packets are very likely our Opus decoder, not Discord

Producer's helper decodes with `opusscript@0.1.1`, one decoder per person. I reproduced a hard failure in that package, offline, with valid packets:

| Decoders alive in one process | Result (valid 20 ms packets, turn-taking) |
|---|---|
| 1 | 0 failures |
| 2 | 0 failures |
| 3 | fails from the third decoder's second turn; after that **every** decode in the process throws |
| 4+ | same |

Cause, confirmed in the package source: `index.js` builds its PCM views as `HEAPU16.subarray(pointer, …)`, which indexes a 16-bit view with a byte pointer. The native side is then handed `byteOffset`, which is 2x the real address, and `_decode` writes each output byte into its own 16-bit slot. So every decode writes about 7,680 bytes at twice the allocated address, outside its own block. With three instances, decoder 1's output lands inside decoder 3's codec state. libopus then hits an internal assertion (`opus_decoder.c line 492`), the WebAssembly runtime aborts, and from then on every opusscript instance in the process throws `memory access out of bounds`.

Why this fits what the owner saw:
- One person = one decoder = no failures. Three people = three decoders = failures.
- Who's-talking kept working, because `helper.mjs` treats a failed decode as "sound arrived, count it as talking" (`entry.peak = 0.5`).
- It also means that in a three-person call the "Ignore quiet noise" setting silently stops working once the abort happens, because every packet reports level 0.5. That is a bug in a feature that is already live.

What I could not confirm: in my reproduction everything fails after the trigger, while the owner's test reported about a fifth. That is consistent with the trigger happening late in that test, but I cannot see the result file. **To confirm in one step:** open `data\discord-test-result.txt` from the three-person run and read the `Bad packet clues` line. `error: memory access out of bounds` or `error: Aborted()` confirms this. `error: Decode error: Invalid packet` would point to the other causes listed under D1.

Fix (tested here): replace opusscript. Both of these decoded 8 simultaneous streams with zero failures and can decode **directly to 16 kHz mono**, which removes the resampling step for speech-to-text:
- `opus-decoder@0.7.12` (eshaz/wasm-audio-decoders, MIT, pure WebAssembly inlined in JS, no native file for Smart App Control to block): 0.05–0.12 ms per frame.
- `@evan/opus@1.0.3` (MIT, ships native and wasm builds): 0.04–0.06 ms per frame. The native build is an unsigned `.node` file, so prefer its wasm entry or `opus-decoder` on the owner's PC.

Repro scripts are in `docs/research/repro/` (`opus-gen-packets.cjs`, `opus-three-decoders.cjs`, `opus-replacements.mjs`). They are the basis for a regression test: three decoders taking turns, zero decode failures.

---

## A. Top picks

### 1. CraigChat/craig — https://github.com/CraigChat/craig
573 stars / ISC / TypeScript monorepo / 1,381 commits, date not shown (verified; dependencies and `recording.ts` read).
- **What:** the best-known multi-track Discord recorder. Maintained by Snazzah, who also wrote `davey` and the DAVE code in `@discordjs/voice`.
- **How:** `@projectdysnomia/dysnomia` pinned to a Snazzah fork commit, `@snazzah/davey ^0.2.1`, native `@discordjs/opus ^0.10.0`, `sodium-native`. Joins with `channel.join({ opusOnly: true })` and listens with `connection.receive('opus')`; the handler gets `(data, userID, timestamp)`.
  - Never decodes for storage. Raw Opus packets are written to Ogg per user; silence is reconstructed later.
  - Per-user queue; re-sorted by RTP timestamp only when a packet arrives out of order; flushed one packet at a time once 16 are queued.
  - Position in the file comes from **local arrival time** (`process.hrtime` × 48,000), RTP timestamp is used only for ordering.
  - Every 50th packet is test-decoded; a failure raises a one-time warning per user but the packet is still kept.
  - Drops packets that are almost all zero bytes (comment: workaround for Cloudflare voice servers whose endpoint starts `c-`).
  - Strips a one-byte RTP header extension when the payload starts `0xBE 0xDE`.
  - Bots it should ignore are removed at the server with voice opcode 15 (Media Sink Wants, value 0 for that SSRC), so their audio is never sent.
  - Counts "Invalidating transition" warnings; 5 in a row without a real packet stops the recording with an encryption warning.
  - Records Discord's built-in soundboard events on the same clock as the audio.
  - Marks itself: `[RECORDING]` in its nickname (removed on stop) and plays a "now recording" clip. Stops when no audio ever arrived after 60 s, when moved, or on clean disconnect.
- **Lesson for Producer:** (1) evidence for which stack is dependable under DAVE (D2); (2) Media Sink Wants to stop receiving the soundboard bot instead of ignoring its packets; (3) the "N recoveries in a row means give up and tell the user" rule; (4) keep a periodic self-check counter visible in the panel.
- **Use as:** (b) patterns. **Caveats:** ISC is permissive, but it is a hosted-service codebase (Redis, Postgres), far too heavy to run alongside.

### 2. discordjs/discord.js `packages/voice` — https://github.com/discordjs/discord.js
Apache-2.0 / TypeScript / stars not checked. Published source of `0.19.2` and `1.0.0-dev.1798070534-0dd570ad2` (the build Producer pins) read in full.
- **What:** the library Producer already uses.
- **How the dev build receives:** `VoiceReceiver.onUdpMessage` maps SSRC to user (map filled only from voice opcode 5 Speaking), rejects non-Opus payload types and non-RTP-v2, transport-decrypts, strips RFC 3550 padding and the header extension, then calls `DAVESession.decrypt(payload, userId)`. Streams now deliver `AudioPacket { payload, sequence, timestamp, ssrc }`. The released 0.19.2 delivers bare buffers with no sequence number.
  - `decrypt` returns `null` (packet silently dropped) on any DAVE failure. Failures while a transition is pending or the session is reinitialising are not counted. Otherwise a **single per-session counter** rises; above `decryptionFailureTolerance` (default **36** in the dev build) it reinitialises the session. One good packet from anyone resets it.
  - The 3-byte silence frame `F8 FF FE` bypasses DAVE.
  - `receiver.speaking` is packet-driven: "start" on first packet, "end" after 100 ms with none.
  - `EndBehaviorType.AfterSilence` ends a stream after a gap; issue #8105 (open) shows short durations cut people off mid-sentence. Producer correctly uses `Manual`.
- **Lesson:** sequence numbers and timestamps are available in the pinned build, so Producer can measure real loss (gaps in `sequence`) separately from decode failures, and rebuild silence from `timestamp`. The helper does not use either yet.
- **Use as:** (a) dependency, already installed. **Caveats:** the dev build is unreleased and needs Node ≥ 24.17; the README states "Audio receive is not documented by Discord so stable support is not guaranteed".

### 3. Snazzah/davey — https://github.com/Snazzah/davey
78 stars / MIT / Rust with Node, Python and Rust packages (verified; release notes read).
- **What:** the DAVE implementation used by discord.js, Dysnomia/Craig, py-cord and songbird.
- **How / what changed:** 0.2.0 (2 Nov 2026) was a breaking rewrite: keys switch only on `prepareTransition` + `executeTransition`; a downgrade keeps old keys for 10 s; newest key tried first; early-arriving nonces tracked (limit 1,000); only Opus silence passes through; fixes a nonce-reuse bug present in 0.1.x. 0.2.1 (12 Dec) kept the welcomed group from being deleted. 0.2.2 and 0.2.3 (both 29 Dec 2026) are security updates (OpenMLS advisories, GHSA-38xc-325j-wg73).
- **Lesson:** Producer's pin (`0.2.3`) is the current, patched release. Libraries not updated for 0.2 break badly (py-cord #3442: voice silent with 0.2.0, fixed by pinning `<0.2`).
- **Use as:** (a) dependency, already installed. **Caveats:** `getDecryptionStats(userId)` exists and would give per-person decrypt counters for the panel; unused so far.

### 4. eshaz/wasm-audio-decoders (`opus-decoder`) — https://github.com/eshaz/wasm-audio-decoders
577 stars / MIT / JS + WebAssembly / npm 0.7.12 modified 2026-08-27 (verified; tested here).
- **What:** libopus compiled to WebAssembly, inlined into the JS file.
- **How:** `new OpusDecoder({ sampleRate: 16000, channels: 1 })`, `await ready`, `decodeFrame(packet)` returns Float32 channel data plus `samplesDecoded` and an `errors` array rather than throwing.
- **Lesson:** direct replacement for opusscript that fixes the headline bug and removes resampling. For loudness, decode at 48 kHz or 16 kHz, either works.
- **Use as:** (a) dependency. **Caveats:** output is Float32, convert to Int16 for faster-whisper if needed.

### 5. serenity-rs/songbird PR #323 — https://github.com/serenity-rs/songbird/pull/323
Open, unmerged (verified). Songbird merged DAVE in PR #291 (28 Mar 2026).
- **What:** the most precise write-up found of why the **start of speech** is lost or garbled under DAVE.
- **How:** five causes: (1) a client that starts transmitting sends 20–50 **padding-only bandwidth-probe RTP packets** in about a second, interleaved with real audio; passed to Opus they fail with InvalidPacket; (2) SSRC cleanup delayed 5 s can delete a rejoining user's new mapping; (3) first DAVE frames arrive milliseconds before the Speaking event that maps the SSRC, and were dropped; (4) and (5) playout-buffer accounting. Fix for (3): hold unmapped frames up to 1 s, replay once the user is known.
- **Lesson:** in `@discordjs/voice` the same early frames are dropped (`if (!userData) return`), so the first syllable of someone's first utterance can be missing. For transcription, Producer should drop empty-after-padding packets itself and accept that a person's very first words after joining may be clipped.
- **Use as:** (d) reference.

### 6. NousResearch/hermes-agent Discord voice receiver — https://github.com/NousResearch/hermes-agent
`plugins/platforms/discord/voice/receiver.py` read in full; PR #168530 read. License and stars not checked.
- **What:** an agent framework whose Discord adapter turns per-user voice into utterances for speech-to-text.
- **How:** constants `SILENCE_THRESHOLD = 1.5 s`, `MIN_SPEECH_DURATION = 0.5 s`; one buffer and one decoder per SSRC; on a decode error the decoder is discarded and recreated; unmapped audio capped at the last 2 s; ffmpeg converts 48 kHz stereo to 16 kHz mono WAV. DAVE fallback rule: if decrypt fails with `NoDecryptorForUser` or `UnencryptedWhenPassthroughDisabled` **and** the frame does not end in `0xFAFA`, treat it as plain Opus; a frame ending `0xFAFA` is always dropped, because Opus "decodes" ciphertext as loud noise. Logs the first 5 failures, then every 200th.
- **Lesson:** the utterance rules (D3) and the `0xFAFA` rule. My own test agrees: random bytes decoded "successfully" 46% of the time, so a decoder never tells you reliably that it was fed garbage.
- **Use as:** (b) pattern.

### 7. Stiven-Gjekaj/stenos — https://github.com/Stiven-Gjekaj/stenos
0 stars / **GPL-3.0-or-later** / Python, py-cord / 348 commits (verified).
- **What:** records each participant separately, produces one timestamped, speaker-attributed transcript, fully local.
- **How:** places each packet on the **media clock it carries** (RTP timestamp), not arrival time; cuts segments at gaps in transmission, no VAD model; removes silence before transcription to reduce invented lines; faster-whisper loaded once. Consent: start/stop announced in text chat, nickname ends `[recording]`, `/record optout` excludes a person's audio and lines, refuses to record if the announcement cannot be posted, no silent mode.
- **Lesson:** the strictest consent model found, and a good shape for Producer's "leave me out".
- **Use as:** (d) reference only. **Caveats:** GPL, study the ideas, do not copy code.

### 8. Fishb0ness/discord-scribe — https://github.com/Fishb0ness/discord-scribe
1 star / MIT / Node / 27 commits (verified).
- **What:** self-hosted note-taker: per-speaker recording, whisper.cpp locally, summary by Claude.
- **How:** Dysnomia pinned to a commit + davey + native `@discordjs/opus` (falls back to opusscript elsewhere, so it would hit the headline bug on such platforms). Assembler reorders by RTP timestamp, drops near-silent packets, pads silence, resamples 48 k to 16 k. Silero VAD model file in front of Whisper to stop hallucinated text; known-hallucination phrase filter; consecutive lines by the same person merged; output `[mm:ss] **Name**: text`. Stops when the channel is empty 15 s, when encryption keeps failing, or nobody speaks for 5 minutes. Only transcript text goes to Anthropic. Announces in chat and renames itself.
- **Lesson:** closest open project to Producer's planned pipeline, including sending only text to Claude.
- **Use as:** (b) pattern.

### 9. Local Discord RPC route (no bot): dichternebel/voice-channel-grabber, iglmx/rusty-overlay, trigg/Discover, SpikeHD's write-up
- voice-channel-grabber — https://github.com/dichternebel/voice-channel-grabber — 27 stars / MIT / C# (verified). Uses a **private Discord application with the user's own Client ID and secret**, redirect `http://localhost:3000/callback`; notes team-owned apps fail with scope errors.
- rusty-overlay — https://github.com/iglmx/rusty-overlay — 1 star / MIT / Rust, Linux only (verified). IPC socket, scopes `rpc` + `rpc.voice.read`, subscribes to `VOICE_CHANNEL_SELECT`, `VOICE_STATE_*`, `SPEAKING_START/STOP`; token cached with 0600 permissions.
- Discover — https://github.com/trigg/Discover — 756 stars / GPL-3.0 / Python GTK, Linux (verified).
- Write-up — https://blog.spikehd.dev/post/to-build-a-discord-overlay (read): Windows pipe `\\?\pipe\discord-ipc-0…9`; AUTHORIZE, token exchange, AUTHENTICATE, then SUBSCRIBE per channel id.
- **Lesson:** see D5. This is a real "free" fallback for who's-talking.
- **Use as:** (b) pattern. **Caveats:** several of these borrow Discord's own StreamKit application ID (207646673902501888) and StreamKit's token endpoint. That is impersonating Discord's app; Producer should use the owner's own application instead.

### 10. omarthailand2231/voice-recv-dave — https://github.com/omarthailand2231/voice-recv-dave
0 stars / MIT / Python / 2 commits (verified). Author says it is not tested on a live call by its test suite.
- **What:** runtime patch adding DAVE decrypt to discord-ext-voice-recv.
- **How:** order is transport decrypt, re-sync key on failure, strip padding, DAVE decrypt. One undecodable frame is replaced by 20 ms of silence instead of killing the reader. `summary()` counters: `ok, fail, nouser, bypass, passthru, reheal, padded, undecodable, e2ee`.
- **Lesson:** that counter set is exactly the health line Producer's panel and test should show. "Replace an undecodable frame with 20 ms of silence" keeps timing intact for speech-to-text.
- **Use as:** (b) pattern.

### 11. lp177/Scriber — https://github.com/lp177/Scriber
1 star / MIT / 25 commits (verified).
- **What:** meeting recorder that writes minutes and **updates a memory file per participant**.
- **How:** after each session a model call receives the participant's current Markdown memory file, the minutes and a transcript excerpt, and rewrites the file as short third-person notes. Recording notice posted in chat names the speech engine, whether audio leaves the machine, and the AI provider and model. Only audio expires (default 30 days).
- **Lesson:** a working example of "keep derived facts, not transcripts", and of a notice that says where data goes.
- **Use as:** (b) pattern. See D6 on Discord's profiling rule before copying per-person memory.

### 12. SakethKanchi/parley — https://github.com/SakethKanchi/parley
40 stars / ISC / Rust binary + Python speech sidecar / 173 commits (verified).
- **What:** self-hosted recorder with per-speaker local transcription and AI notes; has a Windows desktop build.
- **How:** speech engines faster-whisper, Moonshine (small CPU models) and NVIDIA Parakeet TDT 0.6B v3 (described as CPU-friendly); SQLite with full-text search; audio deleted once transcribed; `[REC]` nickname.
- **Lesson:** Moonshine and Parakeet are CPU candidates to include in the planned speech-to-text measurement.
- **Use as:** (d) reference, possibly (c). **Caveats:** unsigned Windows build triggers SmartScreen; Discord library not stated.

---

## B. Also worth knowing

**DAVE and protocol**
- discord/libdave — https://github.com/discord/libdave — 296 stars / MIT / C++ and JS. Discord's own implementation. Reference only.
- DAVE protocol paper v1.1.4 — https://daveprotocol.com/ — frames end `0xFAFA`; silence `F8FFFE` passes unencrypted; every join or leave makes a new epoch with new keys for all senders; old keys kept up to 10 s; a joiner cannot decrypt in-flight media until the transition executes.
- Discord voice docs — https://docs.discord.com/developers/topics/voice-connections — E2EE-only since 1 March 2026; five silence frames end a talk spurt; opcode 15 Media Sink Wants; opcode 5 carries `user_id` + `ssrc`.
- projectdysnomia/dysnomia — https://github.com/projectdysnomia/dysnomia — 68 stars / MIT. Eris fork Craig builds on (via Snazzah's fork).

**Python**
- imayhaveborkedit/discord-ext-voice-recv — https://github.com/imayhaveborkedit/discord-ext-voice-recv — 230 stars / MIT. **No DAVE support**; issues #53 (gibberish after discord.py 2.7.1) and #64 (DAVE request) open with no maintainer reply; #49 "corrupted stream when someone starts their camera" (unknown SSRCs reach the decoder and kill the router thread).
- py-cord PR #3159 — https://github.com/Pycord-Development/pycord/pull/3159 — DAVE receive, **merged 7 Dec 2026**, milestone 2.9.0rc1. Tries all known users when the SSRC is unmapped, falls back to silence, catches OpusError in the router. Earlier attempt #2873 closed; a tester there measured about 7% of packets raising OpusError from a double decrypt.
- siiplasplas/discord-dave-voice-receive — https://github.com/siiplasplas/discord-dave-voice-receive — 2 stars / MIT. 100-line example with a clear pitfall list: user unknown on first packets; receive callback runs on the socket thread; silence is not transmitted; pad with `ts - last_ts - samples_in_packet`.
- PirxcyFinal/discord-voice-transcriber — https://github.com/PirxcyFinal/discord-voice-transcriber — 0 stars / MIT. Hermes receiver extracted; `/listen` requires `acknowledge_consent:true`; drops unmapped DAVE audio rather than misattribute it.
- JeffreySardella/Discord-Word-Tracker — https://github.com/JeffreySardella/Discord-Word-Tracker — 0 stars / no license shown. Per-user word counts from voice with faster-whisper `base.en` int8 on CPU. Same idea as Producer's trackers.
- MaxJafar/DisWhisper — https://github.com/MaxJafar/DisWhisper — 0 stars / 0BSD. Windows app; engines Whisper, SenseVoice, Vosk; keeps chunks in memory only.
- manuyweissel/Discord_audio_summariser — https://github.com/manuyweissel/Discord_audio_summariser — 0 stars / no license shown. Same shape as Producer (Python control plane + voice helper subprocess); finished segments are spooled to disk before ingestion so a restart loses nothing.

**Node bots**
- meanwebuser/discord-voice-transcript — https://github.com/meanwebuser/discord-voice-transcript — 1 star / MIT. Claims discord.js + davey gave "no usable audio" and Craig's Dysnomia path is the tested one. One commit, no versions given; treat as anecdote. `/privacy` command controls recording, identity and transcription consent per person.
- insxnsive/discord-voice-companion — https://github.com/insxnsive/discord-voice-companion — 0 stars / no license shown. `@discordjs/voice 0.19.2` + davey 0.2.0; `/mute-user` stops transcribing one person; plays a filler clip if the model takes over 165 ms.
- abishop1990/discord-ai-voice — https://github.com/abishop1990/discord-ai-voice — 1 star / MIT. End of utterance at 0.7 s silence, minimum 0.4 s; whisper.cpp `base.en`.
- Chronote-gg/Chronote — https://github.com/Chronote-gg/Chronote — 5 stars / **AGPL-3.0**. discord.js; builds its own davey; "deterministic guards" suppress text on quiet audio; no prompt sent with short snippets.
- Kirdock/discordjs-voice-recorder — https://github.com/Kirdock/discordjs-voice-recorder — 34 stars / license not shown. "Save the last X minutes" replay buffer of a voice call, per-user volume, ffmpeg merge.
- astroftl/greenscreen — https://github.com/astroftl/greenscreen — 0 stars / Rust. Bot that emits only `connected / disconnected / speaking / quiet` JSON over WebSocket for OBS overlays. Same design as Producer's helper.
- patcharapon-j/gluniverse-reactive-image — https://github.com/patcharapon-j/gluniverse-reactive-image — 0 stars. Per-player images that change when speaking, pushed to browser sources by server-sent events; adds game state (healthy/bloodied) to the image choice. Idea for per-person pictures tied to Dota state.
- SoTrxII/Pandora — https://github.com/SoTrxII/Pandora — 22 stars / TypeScript, Eris. Simplified Craig; DAVE not mentioned.
- OpenClaw Discord voice — issues #24825 and #22961 read. Added `decryptionFailureTolerance` config and "controlled rejoin after repeated decrypt failures".

**Other languages under DAVE**
- JDA — https://github.com/discord-jda/JDA — DAVE since v6.3.0 via JDAVE (needs Java 25); latest v6.8.0.
- Discord4J — DAVE via libdave-jvm, PR #1344 merged 23 Mar 2026.
- D++ — https://github.com/brainboxdotcc/DPP — 1.4k stars / Apache-2.0. README lists send and receive with DAVE, good Windows support.
- disgoorg/godave — https://github.com/disgoorg/godave — 19 stars / Apache-2.0. cgo bindings to libdave.
- discordgo — DAVE PR #1704 still open (issue #1697). DSharpPlus — only "initial DAVE negotiation" merged (PR #2367). Neither is a safe choice for receive today.
- songbird — DAVE merged, but open receive bugs #310 (silent stalls; reporter added a 15 s no-audio watchdog that rejoins, max 3 times, and a 6 s per-member watchdog), #325 (SSRC reuse plays previous speaker), PR #319 (davey 0.2) still open.

**Overlays**
- Discord StreamKit Overlay — https://streamkit.discord.com/overlay — official, closed source. A browser source that talks to the local Discord client; URL carries server and channel id.
- Kenshin9977/Discord-Overlay and cuppyzh/OBS-Discord-Overlay, kaigemap/discord-streamkit-layer, sndxsu/discord_streamkit_overlay — CSS and channel-following helpers around the StreamKit widget (seen in search, not opened).
- Starchildxx/discord-reactive-images — https://github.com/Starchildxx/discord-reactive-images — 24 stars, Nuxt app linked to Fugi's Reactive Images site; mechanism not stated on the page (unverified).
- firefly844/DeskHUD — https://github.com/firefly844/DeskHUD — 0 stars, Windows. Speaking rings using the user's own Client ID and secret, or a pasted StreamKit URL.

---

## C. Looked at and rejected

- abalabahaha/opusscript — https://github.com/abalabahaha/opusscript — 69 stars / MIT. Out-of-bounds writes with 3+ instances (above); issue #22 open since 2021 with no maintainer reply. **Remove from Producer.**
- `@discordjs/opus` 0.11.0 — native; an unsigned `.node` file is what Smart App Control blocks, and prebuilt coverage for Node 26 is unconfirmed. Not needed.
- `@discordjs/voice` 0.19.2 (released) — depends on davey 0.1.x (nonce-reuse bug), has issue #11653, no sequence numbers. Stay on the pinned dev build.
- discord-ext-voice-recv — no DAVE.
- discord.py — connects under DAVE since 2.7 but has no built-in receive.
- discordgo, DSharpPlus — DAVE incomplete.
- Borrowing the StreamKit client ID — impersonates Discord's application.
- Self-bots / user tokens for capture — against Discord's terms.
- SeaVoice, Scribe-style hosted note-takers — closed source.
- "Kirkland" recorder — no such project found; nearest is Kirdock (listed in B).
- GitHub topic `discord-voice-recorder` — empty. Topic `discord-transcription` — one repo (DisWhisper).
- alperenustun/discord-meeting-bot — transcription is simulated, stale.
- Not opened, seen only in search results: EricStrohmaier/discord-meeting-transcribe-summary, EvelynLimaB/openrecapper, j-mckiern/meeting-scribe, FilippoL/NoteBot, erayd176/dc-voiceTR-bot, jimbottle/discord-transcript-bot, elghaied/discord-meeting-recorder, periniz93/discord-transcription, agentzz1/discord-voice-ai, lancejames221b/openjarvis, KickerMix/Discord-Local-LLM-VoiceChat-Bot, lucassGiordano/voz-ia, Soul-Brews-Studio/voice-bot, purinton/vclogbot, urpagin/vcobserver (these two count time connected, not time talking), djs-voice (lib.rs returned 403).

---

## D. Cross-cutting findings and answers

### D1. Why a fifth of packets failed with three people and none with one

Ranked by fit with the evidence.

1. **opusscript memory corruption with three or more decoders** (reproduced here; see the headline). Not in any issue tracker I could find. Fix: change decoder.
2. **Padding-only probe packets at the start of a talk spurt** (songbird PR #323: 20–50 in about a second). In the pinned `@discordjs/voice`, padding is stripped only when `paddingAmount < payload.length`, so a padding-only packet is passed on whole. By my reading of the code (not observed live), under DAVE it then fails decrypt and is dropped, and shows as a "Decryption failure" rather than a bad Opus packet. Harmless to audio, but it inflates the failure counter.
3. **All-zero packets** from some voice servers (Craig's workaround). Craig drops them before decoding.
4. **Epoch changes.** Every join or leave re-keys everyone. Packets in flight across the change fail for a moment. Snazzah, in discord.js #11419, calls some failures during transitions expected; the library's own comment says 4 on a good connection and 5–24 after a reinitialise. More people and more joining and leaving means more of these, but they are dropped inside the library, not delivered as undecodable.
5. **Fixed already in the pinned versions:** discord.js #11419 (closed by PR #11449, padding strip and RTP guards), #11653 (transition 0 treated as "no transition", closed by PR #11676, davey 0.2, merged 20 Nov 2026). #11441 reported about 34% silent loss around key transitions on 0.19.0 and was closed "not planned" with no analysis.
6. **Still true in the pinned build:** the failure counter is per session, not per person (noted in #11653), so one person's failures count against everyone; and packets from an SSRC not yet mapped to a user are dropped, so first syllables can be lost.
7. Other ecosystems' causes that do **not** apply here because the library already guards them: video or unknown SSRCs reaching the decoder (voice-recv #49), double decrypt (py-cord #2873), ciphertext handed to Opus (voice-recv #53).

Suggested test that proves it fixed: keep the existing five-minute test, switch the decoder, and report four separate numbers per person: packets received, gaps in `sequence` (true loss), DAVE failures from the debug log, and decoder errors. Decoder errors should be zero with three people. Add the offline three-decoder script as an automated test.

### D2. Most dependable combination for per-user audio under DAVE (as of 30 Dec 2026)

- **Node, discord.js family (Producer's):** `@discordjs/voice` dev build dated after 20 Nov 2026 + `@snazzah/davey` ≥ 0.2.1 (0.2.3 has the security fixes) + a WebAssembly Opus decoder that is not opusscript. This is what Producer pins, apart from the decoder. Keep exact pins; it is unreleased code.
- **Most field-proven:** Dysnomia (Snazzah fork, pinned commit) + davey 0.2.x + native `@discordjs/opus`, as run by Craig. Worth switching to only if the discord.js path still misbehaves after the decoder change. It needs a native Opus build, which is the Smart App Control problem again.
- **Python:** py-cord master with PR #3159, which still pins davey below 0.2. Too new to prefer.
- Rust (songbird) and JVM work but have open receive bugs or heavy requirements.

### D3. How bots turn per-user Opus into utterances

Common practice across hermes-agent, discord-scribe, stenos, abishop1990, voice-recv-dave and the py-cord example:
- One buffer and one decoder per SSRC/user. Reset the decoder when the SSRC changes owner (songbird #325) or after a decode error.
- **Timeline from RTP timestamps**, not arrival time: gap = `ts - last_ts - samples_in_packet`; write that much silence. Discord sends nothing during silence, so concatenating packets compresses time.
- **End of utterance:** silence of 0.7 s (conversational bots) to 1.5 s (note-takers); discard utterances shorter than 0.4–0.5 s; none of the projects cap the maximum length, which is a gap Producer should fill (for example cut at 15–20 s).
- **Resample:** most use ffmpeg `-ar 16000 -ac 1`. Better: ask the Opus decoder for 16 kHz mono directly (tested above with both replacement decoders).
- **Undecodable frame:** substitute 20 ms of silence so timing holds.
- **Hallucination control:** strip silence or run Silero VAD before Whisper; phrase blocklist for known inventions; no prompt on very short clips.
- **Ordering across people:** stamp each utterance with its start time on one shared clock, then sort; merge consecutive lines by the same person.
- **Threading:** never do slow work in the packet callback; queue it.

For Producer specifically: the helper should stay "dumb". Decode to 16 kHz mono, send frames with user id and RTP timestamp to Python over a local pipe, and let Python do segmentation with faster-whisper's built-in VAD. Keep audio in memory only.

### D4. Consent, opt-out and making the bot obvious

Patterns found, strongest first:
- Refuse to start if the notice cannot be posted; no silent mode (stenos).
- Notice in the channel's text chat stating what engine is used, whether audio leaves the PC, and which AI provider gets the text (Scriber).
- Nickname marker while listening: `[RECORDING]` (Craig), `[REC]` (parley), `[recording]` (stenos), `[GRABANDO]` (discord-scribe). Needs the Change Nickname permission; Producer's bot currently has only View Channels and Connect.
- Audible "now recording" clip (Craig). Conflicts with Producer's "the bot never makes a sound" rule, so use the nickname and a text notice instead.
- Per-person opt-out command that removes their audio and lines (stenos `/record optout`, companion `/mute-user`, meanwebuser `/privacy`).
- Explicit acknowledgement by whoever starts it (`acknowledge_consent:true`).
- Server allow-list; leave any other server (discord-scribe).
- Stop automatically when the channel empties or encryption keeps failing.
- Best technical opt-out: send Media Sink Wants = 0 for that person's SSRC, so their audio never reaches the PC at all (Craig does this for bots).
- Craig's privacy policy wording worth echoing in the guide: "It is immoral, and in many jurisdictions illegal, to record anyone without their permission or knowledge", and the person who starts it acts on the others' behalf.

### D5. Could Discord's local RPC or StreamKit give who's-talking for free?

Yes, as a fallback, with limits.
- **Zero-code option:** add the StreamKit voice widget URL as a second OBS browser source. Official, no bot. Producer gets no data from it, and the look is Discord's unless restyled with CSS.
- **Data option:** connect to the Discord desktop client's local pipe `\\?\pipe\discord-ipc-0` (documented), AUTHORIZE with scopes `rpc` and `rpc.voice.read`, AUTHENTICATE, `GET_SELECTED_VOICE_CHANNEL`, then SUBSCRIBE to `SPEAKING_START`, `SPEAKING_STOP`, `VOICE_STATE_CREATE/UPDATE/DELETE` and `VOICE_CHANNEL_SELECT`. Discord's docs say unapproved apps work only for the app's owner and up to 50 listed testers, which is exactly the owner's case with the application he already created. voice-channel-grabber confirms a private app with own Client ID and secret works and that team-owned apps do not.
- **What it gives:** who is in the call and who is speaking, including the owner, following channel changes automatically, with no bot in the server and no dependence on DAVE receive. This also solves "the owner does not own the server" for the free features.
- **What it cannot give:** audio, loudness, or transcription. The soundboard bot would show as a speaking user, which still supports the clip counter.
- **Caveats:** needs the Client Secret stored in `.env` and a one-time Authorize click in Discord; Discord's docs steer new projects to the Social SDK and call the WebSocket transport deprecated, so use the pipe; the `rpc.voice.read` scope name comes from the open-source projects, not the docs page.

### D6. Discord's rules the owner should know

Read from Discord's own pages via the help-centre API (the normal pages block automated fetches).
- **Developer Policy** — https://support-dev.discord.com/hc/en-us/articles/8563934450327-Discord-Developer-Policy — effective 8 July 2024. It never mentions voice, audio or recording. Relevant rules:
  - 2: "Do not initiate processes on a user or server's behalf without first obtaining their permission."
  - 3: the app "must respect user decisions to opt out of or block the Application".
  - 15: "Do not use API Data for any purpose outside of what is necessary to provide your stated functionality."
  - 16: "Do not use API Data to: profile Discord users, their identities, or their relationships with other users". Planned features such as "who gets blamed" and per-person patterns sit close to this wording. The owner should read it himself; I am not giving a legal view.
  - 21: "Do not use message content obtained through the APIs to train machine learning or AI models". It names message content, not voice, and Producer does not train models.
- **Developer Terms of Service** — https://support-dev.discord.com/hc/en-us/articles/8562894815383-Discord-Developer-Terms-of-Service — "API Data" is "any data, information, or other content you obtain through the APIs". Requires a privacy policy describing what is collected and how to request deletion, linked in the Developer Portal; deletion when no longer needed or when a user asks; "encryption of the data at rest"; sharing with third parties only as a "Service Provider" bound in writing to use the data only for you (relevant to sending transcript text to Anthropic).
- **Voice receive is unsupported.** Discord staff on discord-api-docs issue #808 (2019): "Until it is documented, it is not supported." The voice docs still have no receive section. It can break without notice.
- **Community Guidelines** — https://discord.com/guidelines — effective 29 September 2025: nothing on recording; rule 3 forbids sharing personal information without consent.
- Recording law varies by place; several of the projects above state that getting everyone's consent is the operator's job.

### Techniques several projects agree on
- Keep raw decode out of the hot path; count and surface failures instead of throwing.
- Separate counters for transport, DAVE, mapping and decode problems.
- A watchdog: if someone is shown as speaking but no audio decodes for several seconds, leave and rejoin, a bounded number of times (songbird #310 users: 15 s whole-call, 6 s per person, 3 attempts; OpenClaw; Craig stops after 5 failed recoveries).
- Pin exact versions of the voice library and davey together; a davey minor bump broke py-cord (#3442).
- Stop the server sending audio you do not want (opcode 15) rather than discarding it.

### Pitfalls to avoid
- opusscript with more than two speakers.
- Trusting a decoder to reject garbage (it accepts about half of random input).
- Short `AfterSilence` durations (discord.js #8105).
- Dropping the first packets of an unmapped SSRC when transcription matters.
- Reusing a decoder after an SSRC changes owner.
- Upgrading davey without the matching voice library.

### Feature ideas not yet in the plan
1. RPC fallback so who's-talking and talk time work with no bot, and include the owner's own speaking state from Discord rather than the Yeti level.
2. Discord's built-in soundboard: the gateway event `VOICE_CHANNEL_EFFECT_SEND` reports `user_id`, `sound_id` and `sound_volume`, so Producer could count who played which clip. This covers Discord's own soundboard; the friends' soundboard is a bot, where the current "bot made sound" method still applies.
3. Call health line in the panel: received, lost, decrypt failures, decode errors per person, plus the DAVE privacy code from `session.voicePrivacyCode` as proof encryption is active.
4. Automatic rejoin watchdog.
5. True opt-out at the server (Media Sink Wants) for anyone who asks to be left out, and for the soundboard bot.
6. Nickname marker while transcription is on, removed when it is off.
7. Per-person pictures that also react to game state.
8. A notice line that states where text goes ("speech is turned into text on this PC; text is sent to Anthropic").
