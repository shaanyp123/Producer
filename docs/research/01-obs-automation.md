# 01 — OBS Studio control, automation and AI control

Researched 2026-12-30. About 75 projects considered. Every repo below was opened unless marked "unverified". GitHub pages fetched here did not show last-commit or release dates, so "last activity" is given only where a page or package index stated it. Where I read source files rather than a README I say so. "Inference" marks my own conclusions.

Producer today (read from `producer/obs.py`, `vision.py`): its own asyncio obs-websocket v5 client, subscribes to General|Scenes|Inputs|Outputs|SceneItems, re-reads everything 0.15 s after any event, retries every 3 s, one request at a time, screenshots the current scene as JPEG.

---

## A. Top picks

### 1. Advanced Scene Switcher (WarmUpTill/SceneSwitcher)
https://github.com/WarmUpTill/SceneSwitcher — 1.6k stars / GPL-2.0 / C++ (OBS plugin) / active (verified; date not shown)

- **What it is:** the standard OBS automation plugin. Macros = list of conditions → list of actions (plus else-actions).
- **How it works (wiki + source read):**
  - 48 condition types: Audio, Clipboard, Cursor, Date and time, Display, File, Filter, Folder watch, Game capture, Hotkey, HTTP, Idle, MIDI, MQTT, Macro, Macro property, Media, Now Playing, OBS stats, OpenVR, Plugin state, Process, Profile, Queue, Recording, Replay buffer, Run, Scene, Scene item order/transform/visibility, Screenshot, Script, Slide Show, Source, Speech Recognition, Stream Deck, Streaming, Studio mode, Timer, Transition, Twitch, USB, Variable, Video, Virtual camera, Websocket, Window.
  - 46 action types, including Audio, Create source, Filter, HTTP, Hotkey, Media, Play Audio File, Recording, Replay buffer, Scene item transform/visibility, Screenshot, Sequence, Random, Source, Streaming, Switch scene, System tray notification, Timer, Twitch, Variable, Wait, Websocket, Window.
  - Conditions chain top to bottom with and/or logic, e.g. `(((Scene) or File) and Audio)`.
  - **Duration modifiers** on any condition: "at least X" (true only after holding X), "exactly X" (one pulse), "at most X", "within the last X" (stays true X after it stops). This is its debounce vocabulary.
  - **When actions run:** always / only when the result changes / when any condition changes / when any condition becomes true.
  - Macros can be paused individually, by group, by another macro or by hotkey. Conditions are polled once per evaluation interval, so short events between checks can be missed.
  - **Video condition** modes: exactly matches, does not match, has changed, has not changed, **has no output** (source is 0×0, "e.g. a game capture with no window"; explicitly not the same as a black image), matches pattern (template match with similarity slider, alpha channel as ignore-mask, restricted area), contains object (Haar cascade, face model by default), contains text (OCR). Wiki says pattern/object checks are expensive; cut cost by restricting the area and lowering check frequency. A hidden source is not rendered, so checks on it fail.
  - **Game capture condition** (source read): listens to the game-capture source's libobs `hooked`/`unhooked` signals and exposes window title, class and executable. Windows only.
  - **Idle condition** (source read): `SecondsSinceLastInput() >= duration` — no keyboard/mouse input for N seconds.
  - **Audio condition** (source read): attaches an `obs_volmeter`, keeps the max peak since the last check, compares in dB or percent, after filters.
  - **OBS stats condition** (source read): FPS, CPU, memory, average render time, render-lagged %, encoder-skipped %, stream dropped %, stream bitrate, recording dropped %/bitrate — all as percentages **since the condition started** (it stores the first counter values and subtracts; a counter going backwards resets the baseline).
  - **External control over obs-websocket** (wiki): vendor `AdvancedSceneSwitcher`, requests `AdvancedSceneSwitcherRunMacro` (name, variables, runElseActions, clientRunId → status completed/failed/stopped/paused/skipped/startedInParallel), `...SetVariables`, `...GetVariables`, `...Start`/`Stop`, `IsAdvancedSceneSwitcherRunning`, `...Message`; vendor events `AdvancedSceneSwitcherMacroFinished`, `...Started`, `...Stopped`.
  - Worked examples in the wiki: cover part of the screen when a pattern is on screen (StarCraft production tab: pattern match once a second in a small area, masked pattern, a second macro reads the first's state instead of matching twice); switch scene when a game capture's window no longer exists; show webcam only when speaking; motion detection ("has changed" + area + duration); split recordings; refresh browser sources by hotkey.
- **Lesson for Producer:**
  - Adopt its rule shape for section 2 ("rules I can see and turn off"): condition(s) + duration modifier + "fire only on change" + actions + else-actions + per-rule pause. That is exactly the data model for learned routines and autonomy levels.
  - Its condition list is the checklist of free signals Producer is not using yet (see D2).
  - The privacy-guard recipe (small-area template match + cover source) is a cheap local alternative to asking Claude to look for the control panel.
- **Use as:** (b) pattern. Optionally (c): the owner could install it and Producer could run named macros through the vendor request, but then a macro containing a Streaming action would bypass Producer's stream rule (see D3).
- **Caveats:** GPL-2.0 — study only, copy nothing. Its Window/Process/Cursor conditions look outside OBS, which Producer's "only looks at OBS's output" rule currently forbids.

### 2. Tom-R-Main/OBS-MCP
https://github.com/Tom-R-Main/OBS-MCP — 7 stars / MIT (bundled protocol docs GPL-2.0) / Rust (TypeScript kept as reference) / 135 commits, active late 2026 (verified)

- **What it is:** the most carefully engineered "AI controls OBS" server found. Small audience, serious design.
- **How it works (README read in full):**
  - **Live-action confirmation:** `OBS_MCP_CONFIRM_LIVE=true` gates start/stop/toggle stream, stop/toggle record, start/stop/toggle of *any output* ("the stream and the recording are outputs too"), and the raw `obs-call-request` / `obs-batch` tools when they carry one of those requests. With clients that can show a prompt, the human is asked and "`confirm: true` from the model does not skip it". "Native grants are single-use and bound to the caller and original request."
  - Every tool carries all four MCP hints (read-only, destructive, idempotent, open-world); raw and batch tools are always marked destructive.
  - `OBS_MCP_READ_ONLY`, tool groups, and an `obs-claim-control` lease (30 min default) so only one agent may change OBS at a time.
  - **Take monitoring while recording:** subscribes to `InputVolumeMeters`, logs any input on a recorded track above −60 dBFS; polls `GetStats` every 2 s; takes a **96-pixel-wide PPM screenshot of the program scene once a second**. "Two black samples in a row raise a warning." Stretches ≥3 s where the picture holds still are logged as stills. Findings are written beside the recording as `<name>.take.json` with scene switches, mutes and output state in seconds from the start.
  - **Still detection that tolerates spinners:** sample at 96 px, compare each pixel's median over the three samples before a moment with the median over the three after; a blinking cursor or spinner does not count as change. README says ffmpeg `freezedetect` could not do this with any single noise threshold.
  - `obs-preflight` (catches conditions where OBS silently botches a recording), `obs-audit-scene` (required items missing/hidden → pass/fail/**unknown** with evidence; never claims the rendered content is right), a `pre-stream-check` prompt (read-only go/no-go).
  - `obs-apply-scene` is declarative: describe the scene wanted; it plans, applies in one batch, re-plans to confirm, and "warns about any listed source that renders at 0×0". `obs-snapshot`/`obs-restore` undo changes.
  - Batches use SerialFrame "so a change to two sources lands on the same frame".
  - **Pitfall recorded:** "OBS's parallel mode is not offered: in obs-websocket 5.7, concurrent parallel batches deadlock its WebSocket server until OBS restarts."
- **Lesson for Producer:**
  - Broken-picture alerts (section 2) can be done locally and free with 96-px screenshots: black = two consecutive dark samples; frozen = no change for N seconds using the median-of-three trick. Claude is only needed for meaning, not for black/frozen.
  - Extend the stream-confirm rule to every route that can start a stream (D1).
  - Adopt pass/fail/unknown for the pre-stream checklist; "unknown" must never be shown as a pass.
  - Write a per-stream event log (scene switches, mutes, clips, warnings with timestamps) — it is the raw material for the recap in section 6.
- **Use as:** (b) pattern. (d) reference for wording of safety rules.
- **Caveats:** V1 demo features target macOS/Linux; thresholds are the author's, not field-proven.

### 3. itznan/obs-mcp (fork of royshil/obs-mcp)
https://github.com/itznan/obs-mcp — 1 star / GPL-2.0 / TypeScript / v1.3.0, OBS 33 (verified)

- **What it is:** full obs-websocket v5 coverage (up to 158 tools) with the clearest small set of guardrail switches.
- **How it works:** `--read-only` (only `Get*` and `Sleep` pass). `--protect-destructive` requires `"confirm": true` for StartStream, StopStream, ToggleStream, RemoveScene, RemoveInput, RemoveProfile, SetCurrentSceneCollection. **Each sub-request in a batch is checked against the same rules before anything is sent.** `--compound` collapses 158 tools into 12 `obs_manage_*` tools. Subscribes to all events and keeps the **latest 100 in a ring buffer** readable by the model. Screenshot tool defaults to 960 px / quality 80 and returns text plus an image. Batch tool exposes SerialRealtime / SerialFrame / Parallel and `haltOnFailure`.
- **Lesson for Producer:** (1) a recent-events ring buffer is cheap context for the brain and for "why did you do that?" — Producer currently throws event content away and just re-reads state. (2) Few compound tools beat many granular ones for a fast model; Producer's Haiku brain should keep a short tool list. (3) Check batches item by item.
- **Use as:** (b) pattern. **Caveats:** GPL-2.0. `confirm: true` here is supplied by the model itself, which is weaker than Producer's human click.

### 4. obs-websocket protocol + obs-browser bindings (official)
https://github.com/obsproject/obs-websocket — 4.4k stars / GPL-2.0 (verified) · https://github.com/obsproject/obs-browser (README and source read)

- **What it is:** the two official interfaces Producer already sits on. Several unused features matter.
- **How it works (protocol.md, `Obs_VolumeMeter.cpp`, obs-browser README/`browser-app.cpp`/`obs-browser-source.hpp` read):**
  - **High-volume events are not in `All`** and need explicit bits: InputVolumeMeters (1<<16), InputActiveStateChanged (1<<17), InputShowStateChanged (1<<18), SceneItemTransformChanged (1<<19). `Reidentify` (op 3) changes the subscription without reconnecting — subscribe to meters only while needed.
  - **InputVolumeMeters** gives per input, per channel `[magnitude×volume, peak×volume, peak]`. Source shows volume is forced to 0 when muted, but **the third number is the raw peak and is still reported while muted**. That is a direct "talking while muted" signal from OBS itself.
  - Close code **4011 SessionInvalidated** ("Kick" in the OBS UI): "clients must not reconnect automatically". Code 4009 = auth failed.
  - `CurrentSceneCollectionChanging`: the doc recommends pausing polling, "requests during a change can cause crashes". `ExitStarted`: OBS is shutting down.
  - `GetStats`: cpuUsage, memoryUsage, availableDiskSpace, activeFps, averageFrameRenderTime, renderSkippedFrames/renderTotalFrames, outputSkippedFrames/outputTotalFrames. `GetStreamStatus`: outputActive, **outputReconnecting**, outputDuration, **outputCongestion**, outputBytes, outputSkippedFrames/outputTotalFrames.
  - `GetSourceActive` → videoActive (on program) / videoShowing. `GetSceneItemTransform` → includes source size.
  - `GetSourceScreenshot`: width/height 8–4096, format list from `GetVersion`, works on any source, not only scenes. `ScreenshotSaved` fires only for the OBS hotkey screenshot.
  - Replay: `SaveReplayBuffer`, event `ReplayBufferSaved{savedReplayPath}`, `GetLastReplayBufferReplay`. Media: `GetMediaInputStatus{mediaState, mediaDuration, mediaCursor}`, `MediaInputPlaybackEnded`, `SetMediaInputCursor`.
  - Audio routing: `SetInputAudioMonitorType` (NONE / MONITOR_ONLY / MONITOR_AND_OUTPUT), `SetInputAudioTracks`.
  - `PressInputPropertiesButton` with `refreshnocache` reloads a browser source.
  - Batches: SerialRealtime, **SerialFrame** (synced to the render thread, `sleepFrames`), Parallel (experimental).
  - Vendors: `CallVendorRequest`, `VendorEvent`, `BroadcastCustomEvent` → `CustomEvent`.
  - Replay buffer length: OBS source (`SimpleOutput.cpp`, `AdvancedOutput.cpp`) reads profile keys `SimpleOutput/RecRBTime` and `AdvOut/RecRBTime` and sets `max_time_sec` on the replay output. So `GetProfileParameter("Output","Mode")` then `GetProfileParameter("SimpleOutput"|"AdvOut","RecRBTime")` returns the length (inference from source; confirm on the owner's PC).
  - **obs-browser:** `window.obsstudio` + window events `obsSceneChanged`, `obsSourceVisibleChanged`, `obsSourceActiveChanged`, `obsStreamingStarting/Started/Stopping/Stopped`, `obsRecording*`, `obsReplaybufferSaved`, `obsVirtualcam*`, `obsExit`, plus custom events. Functions by permission level: `getControlLevel` (none), `getStatus` (READ_OBS), `getCurrentScene`/`getScenes`/`getTransitions` (READ_USER), `saveReplayBuffer` (BASIC), `setCurrentScene`, `start/stopReplayBuffer` (ADVANCED), **`startStreaming`/`stopStreaming`/recording/virtualcam (ALL)**. Default level is `ReadObs` (source). Vendor `obs-browser` request `emit_event {event_name, event_data}` dispatches a custom window event to **all** browser sources.
  - Browser source setting `reroute_audio` ("Control audio via OBS") defaults to **false** (source).
- **Lesson for Producer:** see D1, D3, D4, D5 — almost every open question is answered from these two documents.
- **Use as:** already a dependency. **Caveats:** GPL applies to the server, not to clients speaking the protocol.

### 5. takecheck (z00mggwp/takecheck)
https://github.com/z00mggwp/takecheck — 0 stars / GPL-2.0-or-later / C++ Qt6 plugin / **archived 23 Dec 2026** (verified)

- **What it is:** an OBS dock that notices recording problems while they happen. Useful purely as a tested threshold table.
- **How it works (README):** talking while muted → flagged "after about two seconds" (a fader at zero or a source on no audio track also counts as muted); mic records nothing → 30 s; game/desktop audio silent → 2 min; distortion when the level "stays at the limit"; **black picture → 4 s**; **frozen picture → 1 min**; lost frames → more than 1 in 50 within 10 s; disk → under 10 minutes of space left. Alerts are system notifications so they show over a game. End-of-take list of problem times.
- **Lesson for Producer:** starting thresholds for sections 2 and 5. Note "fader at zero" and "on no track" as extra meanings of muted.
- **Use as:** (d). **Caveats:** GPL, archived, Windows tested only for the black picture.

### 6. worxbend/obs-stats
https://github.com/worxbend/obs-stats — MIT / Rust terminal dashboard (stars not captured; README and docs/alerts.md read)

- **What it is:** a stream-health monitor with the best-reasoned alert rules found.
- **How it works:** one background task owns the socket, reconnects with backoff, and pushes updates over a channel; "the render loop never awaits OBS". Each tick sends **one batched request** for GetStats + GetStreamStatus + GetRecordStatus; every tenth tick adds scenes/inputs/profiles; audio arrives as InputVolumeMeters events. Three loss channels are kept separate: network drops (GetStreamStatus), encoder lag (outputSkippedFrames), render lag (renderSkippedFrames). Verdict HEALTHY / STRAINED / DROPPING. Alert rules: **rate not totals**; default 3 lost frames within a rolling 10 s; cooldown one alert a minute; **nothing fires unless an output is running**; **the first poll only sets a baseline**; **a counter going backwards counts as zero loss**. Each alert names cause, count and the fix ("Lower the bitrate, or enable dynamic bitrate"). Lost connection labels data STALE, never shows zeros.
- **Lesson for Producer:** copy these rules for "Stream health" in section 5. Three separate plain-English messages: internet can't keep up / encoder overloaded / game is starving OBS of GPU.
- **Use as:** (b). **Caveats:** Linux-oriented notifications; irrelevant to the pattern.

### 7. meet-cam-switcher (Pimvandermeer/meet-cam-switcher)
https://github.com/Pimvandermeer/meet-cam-switcher — Python / (stars, license not captured; README read)

- **What it is:** audio-based camera switching over obs-websocket, with unusually good anti-flapping rules.
- **How it works:** reads OBS's own meters. `--gate -40` dBFS to count as talking; `--margin 8` dB louder than the other mic (ignores bleed); `--window 1.5` s of history and the dominant mic needs ≥35% of it ("a cough, a laugh or a dropped pen isn't enough"); `--hold 4` s minimum between switches; `--idle 20` s of silence → wide scene. **Manual override:** pick an unmanaged scene and automation pauses; pick a managed scene and it resumes; a hand-picked scene stays at least `--hold` seconds. Waits for OBS and reconnects.
- **Lesson for Producer:** these five knobs (gate, margin, window, hold, idle) plus "the human's manual choice pauses automation" are the template for any automatic scene switching and for the who's-talking highlight.
- **Use as:** (b).

### 8. Bitfocus Companion OBS module
https://github.com/bitfocus/companion-module-obs-studio — 56 stars / MIT / TypeScript (verified; HELP.md read in full) · host app https://github.com/bitfocus/companion — 2.4k stars

- **What it is:** the most complete catalogue of what a control surface wants from OBS.
- **How it works:** actions include Smart Scene Switcher (preview first, transition if already in preview), Quick Transition (use one transition then restore the previous), volume set/adjust **with a fade**, **Reset Video Capture Device** (deactivate and reactivate), Refresh Browser Source, Send Caption, recording split and chapter, set media file, media scrub, custom raw request. Feedbacks: Streaming Reconnecting, Source Visible in Program, Audio Peaking, Disk Space Remaining, Stream Congestion Level, Media Remaining Time, custom Vendor Event. Variables: kbits_per_sec, render/output/stream skipped and total frames, average_frame_time, free_disk_space, per-source mute/volume/monitor/tracks/source_active/media status.
- **Lesson for Producer:** a ready list of status tiles for the control panel and of self-repair actions (reset a frozen webcam, reload the overlay). `SendStreamCaption` is a route for the planned live captions as real closed captions.
- **Use as:** (b)/(d). MIT, so wording and structure can be reused freely.

### 9. ironystock/agentic-obs
https://github.com/ironystock/agentic-obs — 49 stars / MIT / Go / 163 commits (verified; docs read)

- **What it is:** an MCP server with a local dashboard, SQLite history and background visual monitoring.
- **How it works:** three tool profiles (hybrid 14 tools, direct 12, code 8) rather than 150. Background screenshot "sources" captured on a per-target `cadence_ms`, stored as binary blobs in SQLite, pruned to a max per source, with "adaptive error backoff when OBS is temporarily disconnected or a source is hidden"; cadence adjustable live. Scene **presets** = saved visibility snapshots with diffing. Automation rules run as durable, cancellable tasks. Confirmation by form prompt for stream start/stop and scene/preset/rule deletion — and the README is honest that clients without that feature "can execute those actions without a confirmation prompt". Code Mode has `dry_run` that traces requests without sending. OBS password in the OS keyring; setup by a local URL so the password never enters the model's context. Ten workflow prompts (stream-launch, stream-teardown, audio-check, visual-check, health-check…).
- **Lesson for Producer:** presets-as-visibility-snapshots with diff is the "layouts per scene and per game" feature. Keep a pruned rolling store of recent frames so "what did it look like when that happened?" can be answered. Cancellable routines.
- **Use as:** (b). **Caveats:** confirmation depends on the client; Producer's own panel click is stronger.

### 10. erickb336/obs-mcp
https://github.com/erickb336/obs-mcp — 0 stars / MIT / TypeScript / "Parked (Nov 2026)" (verified; README read)

- **What it is:** a read-only server whose value is its allow-list discipline.
- **How it works:** every one of the 147 documented requests is classified **read / change (56) / guarded (34) / not documented**; only reads run; unknown live requests reported by `GetVersion` are refused. Claims "List requests can crash OBS" (`GetInputPropertiesListPropertyItems`) and refuses them during any active output, checking recording, stream and every entry of `GetOutputList`; an unknown state also refuses. `GetStreamServiceSettings` and `GetProfileParameter` are guarded because they can return keys/tokens. Reply text is reduced to an allow-list; odd Unicode is escaped. `obs_verify_file` runs ffmpeg `astats` + `silencedetect` per audio track (voice track fails on a ≥30 s gap, warns at 10 s).
- **Lesson for Producer:** classify by allow-list, not deny-list, and treat "state unknown" as "refuse". Never let `GetStreamServiceSettings` output reach Claude, logs or memory (it contains the stream key).
- **Use as:** (b). **Caveats:** most tests run against a fake OBS; the crash claim is the author's.

### 11. exeldro plugin family (Replay Source, Source Record, Downstream Keyer, Move)
Replay Source https://github.com/exeldro/obs-replay-source — 180 stars · Source Record https://github.com/exeldro/obs-source-record — 713 · Downstream Keyer https://github.com/exeldro/obs-downstream-keyer — 172 · Move https://github.com/exeldro/obs-move-transition — 956 · all GPL-2.0 (verified; source grepped for vendor requests)

- **How they work:**
  - **Replay Source:** a filter keeps N seconds of one source in memory (async version includes audio); a Replay source plays it. Speed %, backward, end action Hide/Pause/Loop/Reverse, "next scene" on end. Driven by source hotkeys such as `ReplaySource.Replay`, `.Save`, `.HalfSpeed`, `.Restart` — callable through obs-websocket `TriggerHotkeyByName`. No vendor requests found in source.
  - **Source Record:** vendor `source-record`, requests `record_start/pause/unpause/split/add_chapter/stop`, `replay_buffer_start/stop/save`, **`stream_start`/`stream_stop`**. Records or buffers one source (e.g. game without overlay).
  - **Downstream Keyer:** vendor `downstream-keyer`, requests `dsk_select_scene`, `dsk_add_scene`, `dsk_set_tie`, `dsk_add_exclude_scene`… A scene laid over every scene.
  - **Move:** registers vendor `move`; animates sources/filter values.
- **Lesson for Producer:** Downstream Keyer removes the README step "add the overlay to each scene" and gives exclude-scenes for free. Replay Source is the low-latency route for instant replay with slow motion. Source Record gives clean game-only clips.
- **Use as:** (c) plugins the owner installs; Producer talks to them over the protocol. **Caveats:** GPL plugins are fine to *use*; installing anything is an owner decision. `source-record stream_start` is another stream-start route to block.

### 12. FalconOrtiz/obs-mcp-public
https://github.com/FalconOrtiz/obs-mcp-public — 0 stars / MIT / TypeScript / 1 commit (verified)

- **What it is:** OBS server plus a "supervised chat co-producer" for Twitch/YouTube/Kick.
- **How it works:** every write tool **defaults to dry run** and returns the exact request it would send. Stream-key fields are stripped from every result and shown as `[REDACTED]`. "Chat text is wrapped as untrusted data"; instruction-override attempts are flagged; only a fixed set of commands from privileged users map to scene switches and "the model cannot add actions". An approval id is "bound to the exact text and post". Kill switch file "aborts an in-flight model call in under a second". Message de-duplication by id. Kick via verified webhooks; Twitch via EventSub WebSocket.
- **Lesson for Producer:** matches Producer's chat-is-data rule; adopt the approval-bound-to-exact-content idea for pending confirmations and add a panic stop that cancels in-flight Claude calls.
- **Use as:** (d). **Caveats:** one commit, unproven.

---

## B. Also worth knowing

**AI / MCP control**
- royshil/obs-mcp — https://github.com/royshil/obs-mcp — 195 stars / GPL-2.0 / TS+Python. The most-starred; no guardrails, screenshots or events described.
- xDarkzx/OBS_MCP — https://github.com/xDarkzx/OBS_MCP — 37 stars / Apache-2.0 / Python, v0.2.0. 148 tools. `diagnose_av_health` reads GetStats+GetStreamStatus+GetRecordStatus and interprets: render skips → GPU/scene; output skips with low congestion → encoder; high congestion → upload/bitrate; low disk. `clean_audio_input` builds gate→suppression→compressor and skips stages that exist (idempotent). Note: "some OBS requests can block until a user dismisses an OBS-side dialog."
- JLFN/obs-mcp — https://github.com/JLFN/obs-mcp — 13 stars / MIT or Apache-2.0 / Rust. 157 table-driven tools; warns "`Sleep` … blocks the OBS WebSocket pipeline while it runs."
- aaronckj/obs-studio-mcp — https://github.com/aaronckj/obs-studio-mcp — 7 stars / MIT / Python, 0.5.1 (Jul 2026 per PyPI). `dry_run=true` on every mutating tool; `update_text_source`; `health_check`.
- Morkeeth/agentic-obs — https://github.com/Morkeeth/agentic-obs — 0 stars / MIT / Python prototype. Everything is staged in Studio-mode preview; program is taken only by the exact spoken phrase; "Take is always blocked while streaming"; checks expected state before every write and, if Program changed unexpectedly, "uncertain operations disarm control without replay". Notes "OBS has no atomic conditional scene write".
- glenwrhodes/OBSAgent — https://github.com/glenwrhodes/OBSAgent — 1 star / MIT / Python Flask chat docked in OBS, Claude tool loop (max 20 iterations). No safety, vision or memory.
- nyk12312/obs-pilot — https://github.com/nyk12312/obs-pilot — 0 stars / MIT / Windows. Adds platform title/category tools; setup "refuses while OBS streams or records"; config edits keep `.bak-mcp`.
- yshk-mrt/obs-mcp (Presentation Buddy) — https://github.com/yshk-mrt/obs-mcp — 2 stars / MIT / TS. Hackathon project; authors report they could not get screenshots to Claude.

**Macro engines / control surfaces**
- Firebot — https://github.com/crowbartools/Firebot — 494 stars / GPL-3.0 / TS (Electron). OBS effects (file list read): change scene, save replay buffer, create recording chapter, set browser source URL / text / image / media file / colour, toggle filter/mute/visibility, transform source, take screenshot, raw request, start/stop stream. OBS events: connected/disconnected, scene changed, stream/recording started/stopped, replay buffer saved, input mute/volume/active changed, vendor event, OBS exiting.
- Twitchat — https://github.com/Durss/Twitchat — 334 stars / GPL-3.0 / Vue+TS. Triggers that control OBS sources/filters; an "emergency button with custom actions".
- MacroGraph — https://github.com/Brendonovich/macrograph — 307 stars / AGPL-3.0. Node-graph automation for streamers.
- Kruiz Control — https://github.com/Kruiser8/Kruiz-Control — 239 stars / CC BY-NC-ND 4.0. Text-file trigger→action; files in `fileTriggers.txt` run queued, `#noqueue` runs in parallel.
- Macro Deck — https://github.com/Macro-Deck-App/Macro-Deck — 2.2k stars / Apache-2.0 / .NET. Phone/tablet button deck; plugins are "reviewed and signed" and unsigned ones warn.
- OpenDeck — https://github.com/nekename/OpenDeck — 2.7k stars / GPL-3.0 / Rust. Runs Elgato Stream Deck plugins on Windows; switches profile by active window.
- StreamController — https://github.com/StreamController/StreamController — 1.2k stars / GPL-3.0. Linux only.
- Stagehand — https://github.com/DaelonSuzuka/Stagehand — 8 stars / no license shown / Python. Trigger→filter→output with sandboxed Python; "Microphone Voter" mutes all but the loudest mic. Targets old port 4444.

**Health, alerts, checks**
- hyrax0740/obs-mute-alarm — https://github.com/hyrax0740/obs-mute-alarm — 1 star / GPL-2.0 / Windows, OBS 33, v0.1.1. Defaults: speech threshold −50 dB, talk for 800 ms first, 10 s cooldown. A Windows-level or hardware mute sends pure silence, so it needs a second mic to hear you. "Stay silent if the warning would be heard on stream" is on by default.
- univrsal/muted-notification — https://github.com/univrsal/muted-notification — 10 stars / GPL-2.0. Audio filter that reacts to level on a muted source.
- Attentionn/obs-companion — https://github.com/Attentionn/obs-companion — 3 stars / GPL-2.0 / Windows. Replay-saved confirmation, muted reminders, no-signal warnings, "Pause all monitoring" for 5 minutes. **Removed its black-screen and frozen-image checks** from the normal build. Warns OBS mute state "doesn't prove the device is receiving sound".
- mishabvibes/streamguard — https://github.com/mishabvibes/streamguard — 0 stars / GPL-3.0 / Linux. Ready check: audio has signal and isn't clipping, capture devices present, safe bitrate = 70% of measured upload vs OBS bitrate, ingest reachable, disk space. On air: silence 8 s, OBS polled every 2 s, alert sound "routed to an output OBS doesn't capture".
- tjnk24/streamoscope — https://github.com/tjnk24/streamoscope — 3 stars / MIT / React dock + Lua bridge, v0.20.0. Status per output: live / dropping frames / unstable / reconnecting / offline, each with a hint; 2-minute bitrate graph.
- uzusio/AudioCaptureAlert — https://github.com/uzusio/AudioCaptureAlert — 0 stars. Silence timeout default 30 s → Windows notification.
- Remember to Talk — OBS forum resource 2484 (unverified, not opened).

**Auto-switching / replay / privacy**
- tomaae/obs-instant-replay — https://github.com/tomaae/obs-instant-replay — 43 stars / GPL-3.0 / Lua. Replay scene with a media source, nested into other scenes as a picture-in-picture; source read: save buffer, poll `get_last_replay` once a second up to 10 tries, set `local_file` + `close_when_inactive` + `restart_on_activate`, show, hide after a timer. Suggests 15–30 s replays.
- krishabbashyal/obs-game-replay-buffer — https://github.com/krishabbashyal/obs-game-replay-buffer — 0 stars / MIT / Lua+C#. Starts the replay buffer when a game is detected, stops 15 s after it closes, per-game clip folders, tracks 1 mix / 2 game / 3 Discord / 4 mic, save hotkey ignores repeats for 8 s, instant "saving clip" toast.
- neanicc/stream-privacy-guard — https://github.com/neanicc/stream-privacy-guard — 0 stars / GPL-2.0 / C++ OBS filter, alpha, no release. Holds frames 500 ms in a GPU ring, scans a downscaled copy with YuNet faces + PP-OCR text, fuzzy-matches a watch-list and PII/API-key patterns, blurs before encode, **fails closed** (blurs the whole source if a frame misses its deadline). CPU inference on Windows; 52.8% false blur near secrets in its own synthetic test; never live-tested.
- ChefJayTay/fs-source — https://github.com/ChefJayTay/fs-source — 1 star / MIT / Python. MediaPipe face detection (confidence 0.7, check every 0.5 s) shows/hides an OBS source.
- solqubit/dota2-obs-playercam — https://github.com/solqubit/dota2-obs-playercam — 0 stars / GPL-3.0. Dota GSI → OBS; has a "review" screen with a Fix button per failed setup check, asking before each repair.
- Wertucha/obs-autoblur (Tesseract word blur, unverified), Dan-Shields/dota-cams, raorbit/dota-recorder (warns two Game Capture hooks on one game can conflict) — seen in search only, unverified.

**Plugins an AI producer can drive**
- obs-shaderfilter — https://github.com/exeldro/obs-shaderfilter — 850 stars / GPL-2.0.
- Composite Blur — https://github.com/FiniteSingularity/obs-composite-blur — 713 stars / GPL-2.0. Crop/rectangle/source masks: blur a region via `SetSourceFilterSettings`.
- Advanced Masks — https://github.com/FiniteSingularity/obs-advanced-masks — 393 stars / GPL-2.0.
- Source Dock — https://github.com/exeldro/obs-source-dock — 107 stars / GPL-2.0.
- Background Removal — https://github.com/royshil/obs-backgroundremoval — 4.8k stars / GPL-3.0. Segments a 256×144 frame, "runs fast even without a GPU".
- LocalVocal — https://github.com/royshil/obs-localvocal — 1.7k stars / GPL-2.0, v0.6.2. whisper.cpp captions inside OBS; Windows builds for CPU, Vulkan, CUDA and an AMD hipBLAS/ROCm variant; partial transcriptions; word replace filter; output to text source/file/stream captions.
- obs-detect — https://github.com/royshil/obs-detect — 179 stars / GPL-2.0 / **archived Dec 2024**. EdgeYOLO + YuNet; can write detections to a file.
- Aitum Multistream — https://github.com/Aitum/obs-aitum-multistream — 302 stars / GPL-2.0; vendor `aitum-multistream`: `get_outputs`, **`start_output`**, `stop_output`. Aitum Vertical — https://github.com/Aitum/obs-vertical-canvas — 364 stars / GPL-2.0; vendor `aitum-vertical-canvas` with **`start_streaming`**, `save_backtrack`, etc.
- Tuna — https://github.com/univrsal/tuna — 940 stars / GPL-2.0 (now playing). Waveform — https://github.com/phandasm/waveform — 732 stars / GPL-3.0. StreamFX — https://github.com/Xaymar/obs-StreamFX — 4.2k stars / GPL. obs-zoom-to-mouse — https://github.com/BlankSourceCode/obs-zoom-to-mouse — 1.2k stars.

**Client libraries and UIs**
- simpleobsws — https://github.com/IRLToolkit/simpleobsws — 89 stars / MIT / asyncio. `call(timeout=15)`, `call_batch(halt_on_failure, execution_type, variables)`, `emit_batch` (no wait), `wait_until_identified(timeout=10)`. No auto-reconnect.
- obsws-python — https://github.com/aatikturk/obsws-python — 132 stars / **GPL-3.0** / threaded. `on_<event_snake_case>` callbacks. No reconnect or batching documented; "not all endpoints … implemented".
- obs-websocket-py — https://github.com/Elektordi/obs-websocket-py — 275 stars / MIT. `authreconnect` seconds, `on_connect`/`on_disconnect`.
- obs-websocket-js — https://github.com/obs-websocket-community-projects/obs-websocket-js — 777 stars / MIT. `callBatch`, `reidentify`, msgpack build; no auto-reconnect.
- obs-web — https://github.com/Niek/obs-web — 1.5k stars / GPL-3.0 / Svelte. Program/preview refreshed at 1 fps; scene names containing "(hidden)" are hidden, "(switch)" get thumbnails.
- OBS Blade — https://github.com/Kounex/obs_blade — 640 stars / GPL-3.0 / Flutter. Live FPS/CPU/bitrate/dropped frames, chat beside controls, **history of every past stream's statistics**.
- upgradeQ/Streaming-Software-Scripting-Reference — https://github.com/upgradeQ/Streaming-Software-Scripting-Reference — 405 stars / MIT. The OBS Python scripting reference.
- streamgeeks/Awesome-OBS-Plugin-List — https://github.com/streamgeeks/Awesome-OBS-Plugin-List (index used for discovery).
- Listed by obs-websocket but not opened: obws (Rust), goobs (Go), obs-websocket-java, OBSWebSocketAHK.

---

## C. Looked at and rejected

- obsws-python as a dependency — GPL-3.0, and Producer's own async client already does more.
- StreamController — Linux only.
- StreamFX — heavyweight, licence text inconsistent on the page, nothing Producer needs that smaller plugins don't give.
- obs-detect — archived 2024.
- neanicc/stream-privacy-guard as something to install — alpha, no release, never live-tested, CPU-only on Windows. Keep the design ideas only.
- Stagehand — no licence, old port 4444.
- Presentation Buddy, OBSAgent, obs-pilot — thin demos; no safety model.
- Streamer.bot, SAMMI, Touch Portal, Aitum app, MATRIC, SE.Live, Deckboard — closed source (Deckboard unverified).
- Kruiz Control — CC BY-NC-ND licence forbids derivatives.
- dvangennip/web_remote_for_OBS — obs-websocket v4 only (per search result, not opened).
- LHenri88/obs-mcp, DeepBlueDynamics/obsagent, SaviorXTanren/mixer-mixitup — returned 404; unverified.
- Pre-stream checklist plugins — searched; none found that check OBS state (only on-stream to-do overlays such as geerlingguy/obs-task-list-overlay, unverified). Closest real examples: OBS-MCP `obs-preflight`/`pre-stream-check`, streamguard's ready check.

---

## D. Cross-cutting findings

### D1. Open question 1 — keeping risky actions safe

What the best projects do, and what it means for Producer (which already has a 30-second pending confirmation in `core.py`):

1. **Guard every route to the stream, not one request.** OBS-MCP's list is the model. For Producer the complete set to refuse outside the Confirm box is: `StartStream`, `StopStream`, `ToggleStream`; `StartOutput`/`StopOutput`/`ToggleOutput` (the stream is an output); `TriggerHotkeyByName` and `TriggerHotkeyByKeySequence` (OBS has start/stop streaming hotkeys); `CallVendorRequest` (verified in source: `source-record stream_start`, `aitum-vertical-canvas start_streaming`, `aitum-multistream start_output`, and `AdvancedSceneSwitcherRunMacro` can run a macro with a Streaming action); `SetStreamServiceSettings`; any of these inside a batch (itznan and OBS-MCP both check each batch item); and `window.obsstudio.startStreaming()` from a browser source (D5).
2. **Allow-list, not deny-list** (erickb336): classify every request; anything unclassified or new is refused. Producer's brain tools should map to a fixed set of request types and nothing generic.
3. **The model cannot confirm for the human.** OBS-MCP: "`confirm: true` from the model does not skip it". Grants are single-use and bound to the exact request (OBS-MCP, FalconOrtiz).
4. **Dry-run / preview first** for anything structural (FalconOrtiz default, aaronckj flag, agentic-obs Code Mode).
5. **Snapshot before, restore after** (OBS-MCP `obs-snapshot`/`obs-restore`; FalconOrtiz requires a backup path before a live recipe). Producer has Undo; extend it to multi-step routines as one unit.
6. **Check expected state before writing; on surprise, stop and do not replay** (Morkeeth; OBS-MCP "history never authorizes automatic mutation replay"). After a reconnect Producer should never re-send a queued action.
7. **Refuse structural changes while live** (obs-pilot, erickb336, OBS-MCP take lock): no profile/scene-collection switch, no source deletion, no output settings while streaming or recording.
8. **Redact secrets at the source:** never pass `GetStreamServiceSettings` or raw `GetProfileParameter`/`GetInputSettings` values to Claude or logs.
9. **A panic stop** that cancels in-flight model calls (FalconOrtiz kill file) and a visible "who has control" state (OBS-MCP claim).
10. **Honest unknowns:** pass/fail/unknown, and stale data labelled stale (OBS-MCP, obs-stats).

### D2. Open question 2 — automatic behaviours Producer's list is missing

From Advanced Scene Switcher, Companion, Firebot and the scripts:

- **React to "I just went live"**: `StreamStateChanged` started → run the start routine (start replay buffer, start recording, reset counters, start the session log). Producer never starts the stream, but it can react to the owner doing so. Same for stopped → recap.
- **Replay buffer follows the game**: start when a game is detected, stop 15 s after it closes (krishabbashyal).
- **Self-repair**: reload the overlay browser source (`PressInputPropertiesButton refreshnocache`) when its heartbeat stops; "reset video capture device" for a frozen webcam (Companion).
- **Source has no output** (0×0) → alert or fallback scene (ASS).
- **Idle input** as a cheap away signal next to the camera check (ASS Idle).
- **Silence and level rules with durations**: mic dead 30 s, desktop audio silent 2 min, clipping (takecheck, streamguard, Audio Peaking in Companion).
- **Stream reconnecting** (`outputReconnecting`) → private alert and optionally a "technical difficulties" card.
- **Recording chapters** at every clip/moment (`CreateRecordChapter`), and auto-split long recordings.
- **Media ended → clean up** (hide replay, leave Starting Soon when its video ends).
- **Actions only on a specific transition** A→B (ASS), e.g. Gaming→BRB pauses the tilt meter.
- **Timed rotation** of on-screen panels; schedule/time-of-day and stream-duration triggers.
- **Volume fades and ducking** (Companion fade; Stagehand mic voter).
- **Disk space and "minutes of recording left"** (takecheck, obs-stats).
- **Category/title change when the game changes** (ASS Twitch action) — needs the Twitch app decision.
- **Emergency button** with preset actions (Twitchat): one click → BRB + mute + hide chat widgets.
- **Clip-hotkey debounce** (8 s) and an instant "saving…" then "saved" confirmation (krishabbashyal, obs-companion).
- **Layout presets as visibility snapshots with diff** (agentic-obs).
- **Manual override pauses automation** (meet-cam-switcher) — generalise Producer's existing 30-minute hands-off rule to scene switching.
- **Per-stream statistics history** (OBS Blade) feeding habits and recap.

### D3. Open question 3 — detecting black screen / frozen capture / missing source

Agreement across projects: use three layers, cheapest first.

1. **OBS state (free, instant):**
   - Scene item enabled? `GetSceneItemList` / `SceneItemEnableStateChanged`.
   - **Source size 0×0** via `GetSceneItemTransform` (sourceWidth/sourceHeight) = "has no output": game capture not hooked, window gone, camera device missing. ASS and OBS-MCP both rely on this. The game capture's `hooked` signal itself is libobs-only and not on the websocket (inference from ASS source using the signal handler directly).
   - `GetSourceActive.videoActive` for "is it on program".
   - `GetMediaInputStatus` ERROR/ENDED for media.
   - **Overlay visible:** the overlay page hears `obsSourceActiveChanged`/`obsSourceVisibleChanged` and can report to Producer over its existing socket. No screenshot needed for "overlay not visible".
2. **Tiny local screenshots (free, no Claude):** `GetSourceScreenshot` at ~96 px wide, once a second while live. Black = two consecutive dark samples (OBS-MCP) or 4 s (takecheck). Frozen = no change for 3 s+ (OBS-MCP, for dead time) up to 60 s (takecheck, for alerts) — games legitimately hold still in menus, so use the long end and combine with Dota GSI when available. Use the median-of-three comparison to ignore spinners and cursors. **Screenshot the individual source** (game capture, webcam) as well as the program scene, so the alert can say which one is broken. A source hidden everywhere is not rendered and will read as empty (ASS note).
3. **Claude vision:** only for meaning — privacy guard, layout judgement, win screens. Gate it with the local diff so still frames are never sent (this is also the "watching more cheaply" item).

Pitfalls: obs-companion shipped then **removed** black/frozen checks; takecheck's Windows testing covered only black. Expect false positives; start these at Suggest with a cooldown and "only while an output is running".

### D4. Open question 4 — replay on stream with sound going only to the stream

Three working patterns:

- **A. Built-in replay buffer + Media Source (no plugin; what the OBS-bundled script and tomaae do).** `SaveReplayBuffer` → wait for `ReplayBufferSaved` (gives the path; the Lua scripts poll up to 10 s instead) → `SetInputSettings` on a prepared Media Source with `local_file`, `is_local_file`, `restart_on_activate`, `close_when_inactive` → show its scene item → hide on `MediaInputPlaybackEnded` or after the requested seconds. To play "the last N seconds", read `mediaDuration` and `SetMediaInputCursor`. Put the Media Source in its own small "Replay" scene nested into the others (tomaae) so one position serves every scene.
  - **Audio:** a Media Source's sound goes into the stream mix and is only heard on the PC if Audio Monitoring is on. Set `SetInputAudioMonitorType` to `OBS_MONITORING_TYPE_NONE` and it reaches the stream only — this satisfies both "sound goes to the stream only" and "no sound through my speakers". Use `SetInputAudioTracks` to choose which tracks carry it (e.g. keep it off the replay buffer's own track so replays don't contain replays).
  - **Do not** play the clip in the Browser Source overlay: `reroute_audio` defaults to false, so browser-source sound plays through the Windows default device.
- **B. exeldro Replay Source plugin.** In-memory, no file wait, slow motion; trigger `ReplaySource.Replay` etc. with `TriggerHotkeyByName`. Costs memory and a plugin install.
- **C. Source Record plugin.** Per-source replay buffer (game without overlay/webcam) via vendor request `replay_buffer_save`.

Replay length is read from the profile (`RecRBTime`, see A4). Decide which audio track the replay buffer records: krishabbashyal's layout (1 mix, 2 game, 3 Discord, 4 mic) lets a replay exclude friends' voices.

### D5. Open question 5 — what `window.obsstudio` gives the overlay

- **Know its own state without Producer:** `obsSceneChanged` (scene name) to switch per-scene layout in the same frame as the cut; `obsSourceActiveChanged`/`obsSourceVisibleChanged` to report "I'm on air" and to pause animations when not shown; `obsStreamingStarted/Stopped`, `obsRecording*`, `obsReplaybufferSaved`, `obsExit`; `getStatus`, `getCurrentScene` (name, width, height).
- **A second delivery channel from Producer to the overlay:** obs-websocket `CallVendorRequest` → vendor `obs-browser`, request `emit_event {event_name, event_data}` → a window event in every browser source. Put it in a SerialFrame batch with a scene-item change and both land on the same frame.
- **A risk to close:** `browser-app.cpp` adds `obsstudio` in `OnContextCreated` for each script context, with no main-frame check at that point, so the sandboxed widget iframes probably see it too (inference from source; test on the PC). At the default `ReadObs` level a widget could only read status. If the Browser Source's "Page permissions" were ever raised to "All", generated widget code could call `startStreaming()`. Producer should read its own source's `webpage_control_level` with `GetInputSettings`, warn if it is above read level, and `frame.js` should delete or shadow `window.obsstudio` inside the widget frame.
- BASIC level allows `saveReplayBuffer()` from the page; not needed since Producer has the websocket.

### D6. Best practice several projects agree on

- One task owns the socket; UI never waits on OBS; reconnect with backoff; show STALE rather than zeros (obs-stats, agentic-obs, meet-cam-switcher).
- Batch the hot poll (GetStats+GetStreamStatus+GetRecordStatus) into one request; poll slow-changing lists a tenth as often; take audio from events (obs-stats, OBS-MCP).
- Use event payloads to update state instead of re-reading everything (Producer currently re-reads on every event).
- Alerts on rate within a window, with a threshold, cooldown, first-poll baseline and counter-reset handling (obs-stats, ASS stats, takecheck).
- Every automatic switch needs gate + hold + manual override (meet-cam-switcher, ASS duration modifiers).
- Few compound tools for the model (itznan 12, agentic-obs 12–14) rather than 150.
- Alert sounds must not reach the stream (mute-alarm, streamguard); Producer's text-only rule already covers this.

### D7. Pitfalls others hit

- Parallel request batches can deadlock obs-websocket 5.7 until OBS restarts (OBS-MCP README).
- Requests during `CurrentSceneCollectionChanging` can crash OBS (official protocol doc); some property-list requests can crash it (erickb336's claim).
- `Sleep` in a batch blocks the websocket pipeline (JLFN). Some requests block on an OBS dialog (xDarkzx).
- Close code 4011 means do not auto-reconnect; Producer retries every 3 s regardless.
- OBS mute state does not prove the device is delivering sound; a hardware/Windows mute looks like silence (mute-alarm, obs-companion).
- Groups are "very broken under the hood" — use nested scenes (official doc).
- Two game-capture hooks on one game can conflict (dota-recorder).
- Free-form settings objects pass through unvalidated (JLFN) — validate before `SetInputSettings`.
- A hidden source is not rendered, so screenshots/checks of it fail (ASS).

### D8. Feature ideas not yet planned

- "Talking while muted" straight from OBS: subscribe to InputVolumeMeters, use the third (raw peak) value; defaults −50 dB, 800 ms, 10 s cooldown; also treat fader-at-zero and no-track as muted. No second mic capture needed for the OBS-mute case.
- Recent-events ring buffer (last ~100) for the brain and for "why did you do that?".
- A "go live" reaction routine and an emergency button.
- Overlay heartbeat + automatic browser-source reload.
- A one-time "setup review" screen with a Fix button per item (dota2-obs-playercam): overlay present in every scene, page permission level, replay buffer on, websocket auth on.
- Real closed captions through `SendStreamCaption`.
- Recording chapters at every moment and a `.json` timeline beside each recording.
- Downstream Keyer so the overlay sits over every scene without per-scene setup.
- Region blur for the privacy guard by driving Composite Blur's mask settings, or simply a cover source as in the ASS recipe.
- Three-way stream-health wording (network / encoder / render) with the suggested fix.
