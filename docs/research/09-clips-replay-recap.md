# 09 — Clips, instant replay, moment detection, VOD processing, recap

Researched 2026-12-30 by web search and page fetches only. "Verified" means I opened the repository or doc page. GitHub pages fetched this way rarely showed last-commit dates, so "date n/s" means the page did not show one. Star counts are as shown on the day. Anything marked *inference* is my reasoning, not something a page said.

Short version of what matters most:
1. Instant replay in a corner can be done with obs-websocket alone (plus optional ffmpeg). No plugin is required. The official OBS Lua script and the forum scripts all do the same three things: save buffer, point a Media Source at the new file, show it.
2. The replay buffer length is readable from the OBS profile (`RecRBTime`) through `GetProfileParameter`.
3. Projects that auto-clip well use cheap deterministic triggers (game events, loudness against a rolling baseline, chat rate against a rolling baseline) and then merge, pad, cool down and cap. LLMs are used as a second-stage judge, not as the trigger.
4. Twitch markers and clips both need a registered Twitch app and a user token. Kick's public API has no clip, marker or VOD endpoint.
5. I found no mature open-source "end-of-stream recap" generator. The useful patterns come from shorts generators, chapter generators and local clippers.

---

## A. Top picks

### A1. obs-websocket v5 protocol (replay buffer, media, profile, chapters)
- https://github.com/obsproject/obs-websocket — protocol doc at `docs/generated/protocol.md` (verified, read in full across two fetches). Built into OBS; Producer already uses it.
- What it gives this area (field names verbatim from the doc):
  - `StartReplayBuffer`, `SaveReplayBuffer` (no fields), `GetReplayBufferStatus` → `outputActive`, `GetLastReplayBufferReplay` → `savedReplayPath`.
  - Events `ReplayBufferSaved` → `savedReplayPath`; `ReplayBufferStateChanged` → `outputActive`, `outputState`.
  - `GetProfileParameter` (`parameterCategory`, `parameterName`) → `parameterValue`, `defaultParameterValue`.
  - `GetOutputList` → `outputs`; `GetOutputSettings` (`outputName`) → `outputSettings`.
  - `CreateInput` (`sceneName`, `inputName`, `inputKind`, `inputSettings`, `sceneItemEnabled`) → `inputUuid`, `sceneItemId`; `SetInputSettings` (`inputSettings`, `overlay`); `SetSceneItemEnabled`; `SetSceneItemTransform`.
  - `TriggerMediaInputAction` with `OBS_WEBSOCKET_MEDIA_INPUT_ACTION_RESTART` / `_STOP` etc.; `GetMediaInputStatus` → `mediaState`, `mediaDuration`, `mediaCursor`; `SetMediaInputCursor` (`mediaCursor`, ms, no bounds checking); event `MediaInputPlaybackEnded` → `inputName`.
  - `SetInputAudioMonitorType` with `OBS_MONITORING_TYPE_NONE` / `_MONITOR_ONLY` / `_MONITOR_AND_OUTPUT`. My fetch of the current master doc described this request as deprecated in favour of `SetInputAudioMonitorEnabled`; I could not confirm that against the owner's OBS 33 build, so the code should try the old request and fall back (or read `GetVersion.availableRequests`).
  - `CreateRecordChapter` (`chapterName`) — "As of OBS 30.2.0, the only file format supporting this feature is Hybrid MP4." `SplitRecordFile`.
- Lesson: everything in section 6 of the owner's brief ("clip that", instant replay, buffer length) is covered by requests Producer can already send. Use the `ReplayBufferSaved` event instead of polling.
- Use as: (a) already a dependency.
- Caveats: the replay-buffer output's display name is a translated string (`Str("ReplayBuffer")` in OBS source), so look outputs up by `outputKind == "replay_buffer"`, not by name.

### A2. OBS's own `instant-replay.lua` (ships with OBS)
- https://github.com/obsproject/obs-studio — file at `UI/frontend-plugins/frontend-tools/data/scripts/instant-replay.lua` in tag 30.2.3 (verified by reading the file; the path has moved in newer trees, my guesses for the new path returned 404). GPL-2.0.
- How it works: hotkey → calls the replay buffer output's `save` proc → timer every 2000 ms (the code comment says 1 s) calls `get_last_replay` and reads `path`; treats a path equal to the last one played as "not ready"; gives up after 10 attempts → for `ffmpeg_source` sets `local_file` = path and `is_local_file` = true and calls update; for `vlc_source` builds a one-item `playlist` array. Updating an active media source restarts it.
- Lesson: this is the reference algorithm. Producer's version should be the same but event-driven (`ReplayBufferSaved`) and should compare paths the same way to avoid replaying a stale file.
- Use as: (b) pattern. Caveat: GPL; re-implement, do not copy.

### A3. OBS Media Source settings (`obs-ffmpeg-source.c`)
- https://github.com/obsproject/obs-studio `plugins/obs-ffmpeg/obs-ffmpeg-source.c` (verified, read source).
- Settings keys and defaults: `is_local_file` true, `local_file`, `looping` false, `clear_on_media_end` true, `restart_on_activate` true, `close_when_inactive` (no default → false), `speed_percent` 100 (valid 1–200), `hw_decode`, `ffmpeg_options`.
- Behaviour: on activate with `restart_on_activate`, playback restarts; on deactivate it stops and, with `clear_on_media_end`, outputs an empty frame; on media end with `close_when_inactive` the file is released.
- Lesson: create the replay source with `close_when_inactive: true` so the saved file is not held open (forum users report freezes and overwrite problems otherwise), `looping: false`, `clear_on_media_end: true`. `speed_percent: 50` gives slow-motion for free.
- Use as: (d) reference.

### A4. exeldro Replay Source (obs-replay-source)
- https://github.com/exeldro/obs-replay-source — 180 stars / GPL-2.0 / C / date n/s (verified, README read).
- What it is: an OBS plugin that keeps the last N seconds of one source in memory via a filter and plays it back in a "Replay" source, with slow motion.
- How it works: an (async) replay filter on a source holds `Duration` seconds; the filter name must match the Replay source name; the async filter captures audio and video, the non-async one video only. Settings worth knowing: load delay, start delay, maximum replays, visibility action (restart/pause/continue), end action (hide/pause/loop/reverse), next scene, speed percentage, backward, trim front/end hotkeys, save-to-disk, and a **sound trigger** ("load replay when audio exceeds threshold dB"). Memory depends on duration × maximum replays.
- Lesson: (1) "end action: hide" and "next scene" are the right UX defaults for Producer's replay; (2) the built-in sound trigger shows loudness-over-threshold is a long-standing clip trigger; (3) trim-front/trim-end as adjustable values rather than re-saving.
- Use as: (c) optional plugin the owner could install, or (d) reference. Not needed for the planned feature.
- Caveats: needs a plugin install (owner sign-off), GPL (fine as a separately installed plugin, not as copied code). A forum post by another author says it cannot do HEVC. *Inference:* holding raw frames in RAM at 1080p60 is heavy next to Dota.

### A5. hamzaskewl/clippy — chat spike → Claude Haiku → Twitch clip
- https://github.com/hamzaskewl/clippy — 10 stars / MIT / TypeScript / date n/s (verified repo page; raw README path 404).
- What it is: watches Twitch chat on chosen channels, detects spikes, asks Claude Haiku 4.5 whether the moment is clip-worthy, and creates the Twitch clip.
- How it works (from the README): sample once per second; 5 s burst window; baseline = mean of non-zero burst values over a 30-sample window; fire when burst > baseline × adaptive multiplier (1.5–2.5× by channel size) AND burst > 1 msg/s AND channel ≥ 500 viewers; 30 s debounce. A regex "vibe" pass labels funny/hype/awkward/win/loss before the LLM answers. LLM input: last 50 chat messages + streamer name, game, title, viewer count. Output schema: `mood` (hype, funny, rage, clutch, awkward, wholesome, drama, shock, sad), `description` (one sentence), `clipWorthy` (boolean). `LLM_BUDGET_USD` (default 20) pauses classification when spent. OAuth tokens refreshed at startup and every 3 h.
- Lesson: the closest existing design to Producer's "moment spotting": cheap detector → small-model judge with a three-field schema → action, with a budget stop. The 500-viewer floor is an honest statement that chat rate is not a usable trigger on small channels; for the owner, chat should only boost other signals.
- Use as: (b) pattern.

### A6. Segra, RePlays, WatchDog — open-source Medal/Outplayed alternatives
- Segra — https://github.com/Segergren/Segra — 302 stars / GPL-2.0 / C# + web frontend / date n/s (verified). libobs via ObsKit.NET; replay buffer on hotkey; clip editor with waveform; "auto highlights from kill/death tracking" in CS2, League, **Dota 2**, PUBG, Rocket League and others; AMD AMF encode supported; storage limit auto-deletes old recordings. Integration code is under `Backend/Games` (directory seen, files not read).
- RePlays — https://github.com/lulzsun/RePlays — 260 stars / GPL-3.0 / C# .NET 8 / date n/s (verified). libobs recorder that auto-records detected games, with a clip editor.
- WatchDog — https://github.com/thrtn70/WatchDog — 5 stars / GPL-2.0 / C# / date n/s (verified). libobs in-process, 120 s rolling buffer, auto-clips kills/deaths/aces/round wins: CS2 through Game State Integration, Valorant through the Riot client lockfile, Overwatch 2 and R6 by tailing game logs. **Configurable post-event delay and cooldown per event type.** Clips grouped into sessions with per-session stats. NVENC or x264 only.
- Lesson: all three trigger on official game data, not vision. For Dota that means the GSI feed Producer already plans in section 7 is also the best clip trigger. Adopt WatchDog's two knobs (wait X seconds after the event before saving so the aftermath is in the buffer; cooldown) and Segra's storage cap.
- Use as: (c) Segra is a credible stand-alone tool if the owner wants a full clip library; otherwise (b)/(d).
- Caveats: all GPL. They run their own libobs capture, which would be a second capture/encode next to OBS on a GPU that is already busy — not a good fit to run alongside a live stream.

### A7. Flowtter/crispy, EZClips, content-ai — concrete merge/pad/cooldown numbers
- crispy — https://github.com/Flowtter/crispy — 161 stars / MIT / Python (verified). Kill detection by a small neural net on frames (Valorant, Overwatch 2, CS2), image matching (League), OCR (The Finals). Settings: `clip.framerate` (8 fps for NN games, 4 for others), `neural-network.confidence` (0.6–0.8 in examples), `second-before`, `second-after`, `second-between-kills` (merge gap).
- EZClips — https://github.com/corp14x3/EZClips — 0 stars / Apache-2.0 / Python (verified). Template match in a normalised region (x 83–100 %, y 7–25 %), threshold 0.55 (README: <0.50 false positives, >0.70 misses), red-pixel count ≥150 to tell own kills from teammates', check every 120th frame, `KILL_COOLDOWN` 2.0 s, 4 s before + 4 s after, merge kills within 7.0 s, `processed_videos.json` so files are not reprocessed.
- content-ai — https://github.com/buddah0/content-ai — 1 star / MIT / Python (verified). librosa HPSS to isolate percussive sound, RMS on the percussive track, fixed threshold 0.10, min event 0.1 s, pad 1.0 s each side, merge gap 2.0 s, max segment 10 s (keep the highest-energy window), `output.max_segments` 12, `output.max_duration_s` 90. Each run writes `output/run_###/` with `segments.json`, `resolved_config.json`, `run_meta.json`.
- Lesson: every working clipper has the same post-processing chain: detect → pad → merge within a gap → cap length → cap count. Producer's moment spotter needs those five knobs from day one. content-ai's "pure functions in `segments.py`, no I/O" is easy to unit-test with Producer's existing stand-ins.
- Use as: (b) pattern.

### A8. Speech/laughter/sound classifiers that run on CPU
- sherpa-onnx — https://github.com/k2-fsa/sherpa-onnx — 17.0k stars / Apache-2.0 / C++ with Python API / Windows x64 supported (verified repo and docs page). Audio-tagging model `sherpa-onnx-zipformer-small-audio-tagging-2024-04-15`, trained on AudioSet, `model.int8.onnx` 26 MB, real-time factor ≈ 0.03 on one thread (docs figure, hardware not stated), input mono 16 kHz float. Test output for a laugh clip: "Laughter", "Snicker", "Giggle". Same library also does VAD, keyword spotting, speaker diarization and streaming ASR. Docs say `pip install sherpa-onnx`.
- YAMNet — https://github.com/tensorflow/models/tree/master/research/audioset/yamnet (verified README). MobileNet-v1, 521 AudioSet classes, 16 kHz, 0.96 s windows with 0.48 s hop, 3.7 M weights. Community ONNX and TFLite exports exist on Hugging Face (seen in search, not opened).
- PANNs — https://github.com/qiuqiangkong/panns_inference — 278 stars / MIT (verified). `AudioTagging` and frame-wise `SoundEventDetection`, 32 kHz, Cnn14 checkpoint, PyTorch; examples use CUDA.
- LAION CLAP — https://github.com/LAION-AI/CLAP — 2.4k stars / CC0-1.0 (verified). Zero-shot: embed text prompts ("This is a sound of …") and audio, rank by dot product. Examples are CUDA; CPU speed not stated.
- jrgillick/laughter-detection — https://github.com/jrgillick/laughter-detection — 299 stars / MIT / PyTorch (verified). `segment_laughter.py --threshold 0.5 --min_length 0.2`, outputs (start, end) segments; trained on Switchboard; updated Aug 2021.
- ideo/LaughDetection — https://github.com/ideo/LaughDetection — 130 stars / MIT code, CC BY 4.0 models (verified). VGGish features + classifier, `live_inference.py` on a microphone.
- Lesson: laughter/shout detection on the Discord call and the owner's mic does not need transcription or a GPU. The sherpa-onnx tagger is the lightest verified option and is in a library Producer may want anyway for VAD/keyword spotting. Feed it 1–2 s windows per speaker stream from the Discord helper (per-user audio is already separated there), take the scores for "Laughter", "Shout", "Screaming", "Cheering", and treat "two or more people laughing within 3 s" as a moment. This also yields a "laughs per person" stat for the recap at near-zero cost and without storing speech.
- Use as: (a) dependency (sherpa-onnx; install needs owner sign-off) or (b).
- Caveats: AudioSet scores are independent per class; thresholds must be tuned on the owner's own audio. Depends on the Discord packet-decode problem being fixed first. The audio-tagging model's own licence is not stated on the docs page.

### A9. Shorts generators — how LLMs pick highlights from transcripts
- AI-Youtube-Shorts-Generator — https://github.com/SamurAIGPT/AI-Youtube-Shorts-Generator — 6.9k stars / MIT / Python (verified). faster-whisper locally; an LLM first classifies content type and density, then ranks against `VIRALITY_CRITERIA` (hook moments, emotional peaks, quotable lines, conflict…); candidates scored 0–100; output per clip: `title`, `start_time`, `end_time`, `score`, `hook_sentence`, `virality_reason`. Videos over 1800 s are split into 1200 s chunks with 60 s overlap; candidates overlapping >50 % are deduplicated keeping the higher score. Local crop: OpenCV face tracking with smoothing.
- artbyjazi/autoclip — https://github.com/artbyjazi/autoclip — 697 stars / MIT / Python + React (verified). Stages "ingest → prepare → transcribe → highlights → reframe → captions → export", each writing artifacts to a per-job folder so a retry resumes at the failed stage. **The LLM returns word indices, not timestamps; times are looked up from measured word timings.** Shots are detected first so a crop path never interpolates across a cut. Audio normalised to −14 LUFS. Prompt kept as a versioned file `prompts/highlight_v1.txt`.
- mutonby/openshorts — https://github.com/mutonby/openshorts — 11.0k stars / MIT core, separate commercial licence for `cloud/` (verified). faster-whisper word timestamps + PySceneDetect boundaries → Gemini Flash-Lite picks 3–15 moments of 15–60 s with a virality score; only the transcript goes to the LLM. Four layout modes for vertical (TRACK, GENERAL blurred background, SPLIT, SCREENCAST). Ships an MCP server and HMAC-signed completion webhooks.
- FujiwaraChoki/supoclip — https://github.com/FujiwaraChoki/supoclip — 4.7k stars / **noncommercial source licence** (verified). Accepts Twitch and Kick links; per-clip hook/engagement/value/shareability scores; feeds real view/like numbers back into later selection.
- ClipsAI — https://github.com/ClipsAI/clipsai — 937 stars / MIT / Python (verified). WhisperX → `ClipFinder().find_clips()` on the transcript → `resize()` to 9:16 using pyannote diarization; aimed at talk-heavy video.
- FunClip — https://github.com/modelscope/FunClip — 6.7k stars / MIT (verified). Paraformer ASR with token timestamps, hotwords, speaker-ID clipping; LLM is sent the SRT plus the user prompt and must reply in a fixed timestamp format.
- Lesson: for the recap, quote of the night and any "best moments" list: (1) never let the model write timestamps — give it numbered lines and have it return indices (autoclip, and the chapter article in B); (2) classify first, then rank with explicit criteria and a 0–100 score plus one-sentence reason; (3) chunk with overlap and dedupe; (4) keep prompts as versioned files; (5) per-stage artifacts so a failed recap can resume without paying twice.
- Use as: (b) pattern. Running any of these as-is is (c), after the stream, on the recording.
- Caveats: all are tuned for talking-head content; gameplay with three voices is harder. supoclip's licence rules it out for anything but personal use.

### A10. Twitch Helix: Create Clip and Create Stream Marker
- https://dev.twitch.tv/docs/api/reference/clips , `/streams` , https://dev.twitch.tv/docs/api/clips/ , https://dev.twitch.tv/docs/authentication/getting-tokens-oauth/ (all verified).
- See D3 question 5 for the full answer. Key point for design: register the app as a **Public** client and use the **Device Code** flow, so there is no client secret to store and no local redirect server.

### A11. Markers and timelines inside OBS
- StreamUP Chapter Marker Manager — https://github.com/StreamUPTips/obs-chapter-marker-manager — 31 stars / GPL-2.0 (verified). Chapters from dock, hotkeys, websocket or automatically on scene change (with an ignore list); exports text, FCPXML, Premiere XML, Resolve EDL (colour-coded by how the marker was made); embeds chapters in Hybrid MP4. Vendor `streamup-chapter-manager`: requests `setChapterMarker`, `getCurrentChapterMarker`, `setAnnotation`; events `ChapterMarkerSet`, `AnnotationSet`. Only works while recording.
- OBSInfoWriter — https://github.com/partouf/OBSInfoWriter — 186 stars / MPL-2.0 / C++ (verified). Writes hotkey and (per forum notes) scene-change timestamps to a text log with **separate stream and recording timers**; the recording timer pauses with the recording. Forum notes say it can also write a basic EDL.
- OBS Local Stream Marker — https://github.com/honganqi/OBS-Local-Stream-Marker — 20 stars / MIT / Lua (verified repo and forum page). CSV columns: marker wall time, stream start time, stream timestamp, recording start time, recording timestamp.
- Lesson: every marker tool stores **both** the stream timecode and the recording timecode, because they differ and both are needed later (Twitch VOD links vs cutting the local recording). Producer's activity journal should do the same, and can add `CreateRecordChapter` so the local recording gets named chapters with no plugin (needs Hybrid MP4 as the recording format).
- Use as: (b) pattern; chapters through core websocket are (a).

### A12. Chat-rate highlight finders (for VODs and live)
- xurei/twitch-highlights-logger — https://github.com/xurei/twitch-highlights-logger — 34 stars / GPL-3.0 / JS (verified). Sliding time windows; flags when messages matching a filter reach a threshold.
- David-Fryd/chat-analyzer — https://github.com/David-Fryd/chat-analyzer — 17 stars / MIT / Python (verified). `--highlight-metric usersPSec|chatsPSec|activityPSec`, `--highlight-percentile`, `--interval`; one JSON output.
- emso-c/stream-analyser — https://github.com/emso-c/stream-analyser — 2 stars / GPL-3.0 / Python (verified). Frequency table → moving average → convolution smoothing → spikes; each highlight gets intensity tier, top keywords and a guessed context (funny/cute/scary) from a keyword file.
- hougesen/twitch-highlight-finder — https://github.com/hougesen/twitch-highlight-finder — 9 stars / MIT / Rust (verified). Scores emote frequency rather than words so it is language-independent; imports BTTV/FFZ emote lists.
- Lesson: count **unique chatters per window**, not just messages (one spammer is not a moment); use a percentile or a rolling baseline, not a fixed number; emote/keyword bags give a free "mood" label.
- Use as: (b) pattern.

### A13. PySceneDetect, auto-editor, LosslessCut, TwitchDownloader — post-stream toolbox
- PySceneDetect — https://github.com/Breakthrough/PySceneDetect — 6.0k stars / BSD-3-Clause / Python / v0.7.4 shown as 5 Dec 2026 (verified). ContentDetector (example threshold 27.0), AdaptiveDetector, ThresholdDetector (fades).
- auto-editor — https://github.com/WyattBlue/auto-editor — 6.7k stars / Unlicense / Nim (verified). Default `--edit audio:threshold=0.04`, `--margin 0.2s`; exports Premiere/Resolve/Final Cut/Kdenlive timelines.
- LosslessCut — https://github.com/mifi/lossless-cut — 47.8k stars / GPL-2.0 (verified). Keyframe cutting without re-encode; imports/exports segments as CSV/EDL/chapters; CLI and HTTP API.
- TwitchDownloader — https://github.com/lay295/TwitchDownloader — 4.2k stars / MIT / C# (verified). CLI `videodownload`, `chatdownload`, `chatrender`; chat as JSON.
- Lesson: Producer does not need to build an editor. If its timeline exports a CSV/EDL of moments, the owner can open the night's recording in LosslessCut with every moment already marked.
- Use as: (c) tools alongside; PySceneDetect could be (a) (BSD).

---

## B. Also worth knowing

OBS and replay
- exeldro/obs-dir-watch-media — https://github.com/exeldro/obs-dir-watch-media — 49 stars / GPL-2.0 (verified; README is one line). Filter that loads the newest/oldest file in a folder into a media source. Forum threads report it playing the oldest file or accumulating a playlist unless cleared. Websocket `SetInputSettings` is more predictable.
- exeldro/obs-source-record — https://github.com/exeldro/obs-source-record — 713 stars / GPL-2.0 (verified). Record or replay-buffer a single source through a filter. Would allow a clean (no overlay) replay; plugin install.
- Aitum/obs-vertical-canvas — https://github.com/Aitum/obs-vertical-canvas — 364 stars / GPL-2.0 (verified). Second 9:16 canvas in OBS; the chapter plugin above writes chapters into its recordings. Real-time alternative to post-hoc auto-crop.
- WarmUpTill/SceneSwitcher (Advanced Scene Switcher) — https://github.com/WarmUpTill/SceneSwitcher — 1.6k stars / GPL-2.0 (verified page; feature list is in its wiki, not read). In-OBS macro engine. Overlaps heavily with Producer's planned rules; reference for rule UX.
- Dyvinia/OBSAutoReplay — https://github.com/Dyvinia/OBSAutoReplay — 13 stars / no licence shown / Python (verified). Starts the replay buffer when a Game Capture has output, moves saved clips to `Replays/<game>/`, Windows toast on save.
- redraskal/obs-replay-folders — https://github.com/redraskal/obs-replay-folders — 13 stars / MIT / Lua (verified). Sorts replay saves into per-game folders.
- Tomaae "Picture-in-Picture Instant Replay" — OBS forum resource 746 (verified forum page; the GitHub URL I guessed 404'd). Lua, PiP replay, viewers could trigger by chat command (Producer must not copy that part). Last update Oct 2019.
- OBS forum "Advanced replay buffer" by upgradeQ (May 2026, verified thread). OBS custom FFmpeg output → Windows named pipe → Python 200 MB ring buffer → second pipe into a media source. Proof of concept; shows the buffer can live outside OBS, but it takes over the recording output.
- gpu-screen-recorder — https://git.dec05eba.com/gpu-screen-recorder/about/ — GPL-3.0, **Linux only** (verified). Replay kept as encoded video in RAM; `-bm cbr` for predictable memory; `gsr-cli save-replay <seconds>` saves a chosen duration — the "save only the last N seconds" idea.
- ReplaySorcery — https://github.com/matanui159/ReplaySorcery — 872 stars / GPL-3.0 / Linux only (verified).

Game-event triggers
- WTFender/csgobs — https://github.com/WTFender/csgobs — 8 stars / no licence shown / Go (verified). CS:GO GSI → local server → OBS browser source animation on multi-kills.
- Search also surfaced, not opened: `killclipper` (Minecraft mod that saves the OBS replay buffer on kills via obs-websocket), `CS2-insight-agent`, `Dan-Shields/dota-cams` (Dota GSI + obs-websocket for camera switching), `antonpup/Dota2GSI`, `MrBean355/dota2-gsi`. Unverified.

Clippers and highlight tools
- bendawg2010/Auto-clipper — https://github.com/bendawg2010/Auto-clipper — 17 stars / MIT / Python Flask (verified). Modes: pixel CV, YOLO, voice phrases, hybrid. Voice mode transcribes the VOD and clips the 30 s before "clip it / clip that / save that". Per-game profiles in a file plus `custom_profiles.json`.
- nirvagold/stream-clipper — https://github.com/nirvagold/stream-clipper — 7 stars / MIT / Rust + Svelte (verified, 3 commits). RMS loudness against a baseline + WebRTC VAD + chat keywords/spikes, with a **combo bonus** when audio and chat overlap, automatic merging and user padding. No numbers published.
- Aseiel/VideoHighlighter — https://github.com/Aseiel/VideoHighlighter — 570 stars / **AGPL-3.0** (verified). Scores scene, motion, audio, objects, actions and transcript; report shows a per-signal point breakdown for each kept moment; claims Intel/AMD/NVIDIA GPU support via OpenVINO docs.
- noah-grimaldi/auto-gaming-montage-maker — https://github.com/noah-grimaldi/auto-gaming-montage-maker — 65 stars / licence not shown / Python (verified). YOLOv8 per game or template matching; `skip_frames` 2–100.
- CGodiksen/highlightly — https://github.com/CGodiksen/highlightly — 1 star / MIT (verified). CS from demo files, Valorant/League from OpenCV kill feed; discontinued for copyright reasons on the uploaded matches.
- kamilstanuch/Autocrop-vertical — https://github.com/kamilstanuch/Autocrop-vertical — 484 stars / licence not shown / Python (verified). PySceneDetect → YOLOv8 people on each scene's middle frame → per scene TRACK (tight crop) or LETTERBOX; raw frames piped to ffmpeg; 8–14× real time on an M1.
- mli/autocut — https://github.com/mli/autocut — 7.9k stars / Apache-2.0 (verified). Whisper → Markdown; you tick the sentences to keep; it cuts the video.
- m1guelpf/auto-subtitle — https://github.com/m1guelpf/auto-subtitle — 2.3k stars / MIT (verified). Whisper + ffmpeg burn-in.
- WhisperX — https://github.com/m-bain/whisperX — 27.3k stars / BSD-2-Clause (verified). Word timestamps by wav2vec2 alignment, pyannote diarization, runs on CPU with `--compute_type int8`.
- RayVentura/ShortGPT — https://github.com/RayVentura/ShortGPT — 8.3k stars / MIT (verified). Generates new shorts from scripts; does not clip existing video.

Twitch/Kick tooling
- twitch-dl — https://github.com/ihabunek/twitch-dl — 759 stars / GPL-3.0 / Python (verified).
- xenova/chat-downloader — https://github.com/xenova/chat-downloader — 1.2k stars / MIT / Python (verified). Twitch and YouTube live/past chat with `time_in_seconds`; no Kick.
- Zibbp/ganymede — https://github.com/Zibbp/ganymede — 1.0k stars / GPL-3.0 / Go (verified). Self-hosted Twitch **and Kick** archiver with chat replay and category chapters; Kick clips unsupported.
- Brisppy/twitch-archiver — https://github.com/Brisppy/twitch-archiver — 103 stars / AGPL-3.0 (verified).
- jenslys/autovod — https://github.com/jenslys/autovod — 132 stars / MIT / shell (verified). Streamlink records Twitch/Kick live and uploads to YouTube.
- offish/twitchtube — https://github.com/offish/twitchtube — 623 stars / MIT (verified). Compiles top clips and uploads to YouTube by Selenium browser automation (fragile, ToS risk).
- mangosango/clive — https://github.com/mangosango/clive — 24 stars / GPL-3.0 (verified). Posts clip links seen in chat to Discord.
- ShaneIsrael/fireshare — https://github.com/ShaneIsrael/fireshare — 1.6k stars / GPL-3.0 (verified). Self-hosted clip library with share links, game tagging, browser trimming.

Recap, summaries, quotes, chapters
- theubie/OpenTAAI — https://github.com/theubie/OpenTAAI — 4 stars / AGPL-3.0 (verified). Reads a chat log file, summarises chat for the streamer no more often than `--llm_interval` (default 20 s), nudges when chat is silent for `--inactive_chat` seconds. It speaks through TTS, which Producer must not do.
- justcodeit7/ytdl_summarizer — https://github.com/justcodeit7/ytdl_summarizer — 0 stars / licence unclear (sidebar Apache-2.0, README MIT) (verified). Chapters without an LLM deciding boundaries: ~30 s windows → TF-IDF cosine similarity between neighbours → lowest-similarity points become boundaries (5–12 chapters, minimum spacing) → LLM only writes titles. Output `summary.json` with `metadata`, `transcript`, `summary`, `chapters`, `artifacts`.
- DEV article "Auto-generate video chapters with Whisper + an LLM without hallucinated timestamps" (verified). Numbered transcript `[index] text`; model returns `{start_segment, title}`; code maps indices to times; first chapter must be index 0; JSON mode, temperature 0.2; YouTube ignores all chapters unless the first is `00:00`.
- mediar-ai/screenpipe — https://github.com/mediar-ai/screenpipe — 22.9k stars / **source-available commercial licence** (verified). SQLite + FTS5 timeline of screen and audio; "pipes" are markdown files with a prompt and a schedule; built-in `day-recap` ("accomplishments, key moments, unfinished work"). Reference only.
- Zackriya-Solutions/meetily — https://github.com/Zackriya-Solutions/meetily — 33.9k stars / MIT (verified). Local meeting transcription + summary; template details not on the page.
- Quote systems: PhantomBot — https://github.com/PhantomBot/PhantomBot — 854 stars / GPL-3.0 / Java (verified page; quote feature seen only in search snippets mentioning username and game fields). Firebot — https://github.com/crowbartools/Firebot — 494 stars / GPL-3.0 (verified page; quotes, clip and marker effects not described on the page — unverified). StreamElements docs (closed source) store per quote: ID, text, date, game, who added it.

---

## C. Looked at and rejected

- Streamlabs Desktop — https://github.com/streamlabs/desktop — GPL-3.0; README and tree view mention no highlighter or replay code; too large to mine.
- Streamer.bot, SAMMI, Medal, Outplayed, Powder, Eklipse, OpusClip, Klypra — closed source.
- Kick public API for clips/markers — https://docs.kick.com — no such endpoints or scopes (see D3 Q5).
- Third-party Kick clip scrapers (Apify, ScrapeCreators, etc.) — unofficial, ToS risk.
- `maximehip/MXClip`, `raw README of hamzaskewl/clippy`, `Tomaae/OBS-PiP-Instant-Replay`, `Segergren/Segra/tree/main/Games` — 404 at the URLs tried.
- `auto-highlighter-py` (PyPI) — page would not load; unverified.
- adocilesloth "Instant Replay" C++ plugin, "Additional Replay Buffer" forum script (moviepy trimming), `MFGAVIN/OBS-Alternative-to-Shadowplay`, `flerouwu` gist — seen in search only; old or trivial.
- Dota replay parsers (skadistats/clarity, dotabuff/manta, odota/parser, whanyu1212/gem-dota) — work on `.dem` files after the match, not live; another researcher's area. Seen in search only.
- Research code (bagasjiwanta/llm-frame-segmentation, K-frames, AHA, HL-CLIP) — papers; GPU-bound; not opened.
- HA6Bots TCCG, dloez/Clipper-v2, casperkristiansson uploader, Sniffly merger — "top clips of other channels" compilation bots; not the owner's use case and a copyright risk.
- Awesome lists (juancarlospaco/awesome-streaming-tools, NextNextStep/awesome-live-streaming, dbuentello/awesome-twitch-dev) — seen in search; no clipping section reported; not opened.
- Self-hosted SullyGnome-style stats: searched twice; nothing verified worth listing (markksantos/streamcount, MatD1/SimpleDash seen in search only).

---

## D. Cross-cutting findings

### D1. Techniques several projects agree on
1. **Trigger cheap, judge later.** Deterministic detectors (game events, loudness, chat rate) produce candidates; an LLM or the user decides what is kept (clippy, autoclip, AI-Youtube-Shorts-Generator).
2. **Relative thresholds.** Baseline over the recent past × multiplier (clippy, stream-clipper) or percentile of the session (chat-analyzer). Fixed thresholds appear only in single-purpose tools (content-ai 0.10 RMS, EZClips 0.55 match).
3. **Pad → merge → cap.** Pre/post padding (1–4 s for kills, 30 s for voice "clip that"), merge candidates within 2–7 s, max clip length, max clips per run, cooldown 2–30 s.
4. **Official game data beats vision** wherever it exists (Segra, WatchDog, highlightly for CS).
5. **LLM returns indices or enums, never timestamps or free text**; code attaches real times.
6. **Keep two clocks** on every marker: stream time and recording time (InfoWriter, Local Stream Marker), plus wall time.
7. **Per-run folder with resolved config and results** (content-ai, autoclip, ytdl_summarizer) so a result can be explained and a failed stage resumed.
8. **Stream-copy trimming** with ffmpeg rather than re-encoding (EZClips, WatchDog, LosslessCut).
9. **Budget stop** on any automatic LLM step (clippy `LLM_BUDGET_USD`) — Producer already has this.

### D2. Pitfalls others hit
- Media source keeps the replay file open or replays a stale file → set `close_when_inactive`, use a new path each time, compare against the last path (official Lua does this).
- Replay file not ready immediately after the save call → wait for `ReplayBufferSaved` (official script polls up to 20 s).
- Dir Watch Media plays the oldest file / builds a playlist (forum reports).
- Stream copy can only cut on keyframes: "last 10 s" becomes 10 s plus up to one keyframe interval (ffmpeg docs: with stream copy the segment between seek point and position "will be preserved").
- Chat-rate detection is useless on small channels (clippy refuses under 500 viewers).
- Kill-feed vision breaks when the HUD is moved or rescaled (crispy FAQ), and coarse frame sampling misses fast kills (EZClips).
- Create Clip is asynchronous and can silently fail; verify with Get Clips. `vod_offset` is null for minutes after creation.
- Stream markers fail when VOD storage is off, in the first seconds of a stream, and on reruns/premieres.
- Chapter embedding needs Hybrid MP4; the StreamUP plugin has had breakage on new OBS versions (forum reports for OBS 32).
- Uploaders built on browser automation (twitchtube) break often and risk account action.
- Local clippers that embed libobs start a second capture and encoder; WatchDog does not support AMD encoding at all.
- Licence traps: supoclip (noncommercial), screenpipe (source-available), VideoHighlighter / twitch-archiver / OpenTAAI (AGPL), most OBS plugins and clippers (GPL).

### D3. Answers to the open questions

**Q1. Most reliable way to play "the last N seconds" in a corner, sound to stream only. Plugin needed?**
No plugin is needed. obs-websocket alone is enough; ffmpeg is optional and only used to trim. This is what the official Lua script and the forum scripts do, moved to websocket.

One-time setup (Producer can do it through websocket, then the owner never touches it):
1. Check the replay buffer is enabled and read its length (Q2). If `GetReplayBufferStatus.outputActive` is false, `StartReplayBuffer`. (This is not starting the stream, so it does not conflict with the Confirm rule, but it should be an autonomy-level behaviour.)
2. `CreateInput` with `inputKind: "ffmpeg_source"`, name e.g. `Producer Replay`, `sceneItemEnabled: false`, settings `{is_local_file: true, local_file: "", looping: false, restart_on_activate: true, clear_on_media_end: true, close_when_inactive: true, hw_decode: false}`. Add it to each scene with `CreateSceneItem`, or put it in one nested scene that is added to each scene.
3. `SetSceneItemTransform` to the corner (bounds box, e.g. 640×360), above the game and below Producer's overlay browser source so the overlay can draw a "REPLAY" label and border over it.
4. Audio: set monitoring to `OBS_MONITORING_TYPE_NONE` ("Monitor Off"). OBS forum answers state that Monitor Off means the source "still gets recorded/streamed" but is not heard on the monitoring device; "Monitor and Output" is the mode that would play in the headphones. Read the type back at start-up and before every replay and refuse to play if it is not NONE — that turns the owner's "no sound through my speakers" rule into a checked invariant. Nothing is played by Windows, so Desktop Audio capture cannot pick it up a second time.

Per replay ("replay the last 12 seconds"):
1. Clamp N to the buffer length.
2. `SaveReplayBuffer`; wait for the `ReplayBufferSaved` event and take `savedReplayPath` (timeout ~10 s, fall back to `GetLastReplayBufferReplay` and require the path to differ from the previous one).
3. Trim, option A (ffmpeg, no re-encode, well under a second): `ffmpeg -sseof -N -i <saved> -c copy -avoid_negative_ts make_zero <data/replays/replay-<time>.mp4>`. ffmpeg docs: `-sseof` seeks "relative to the end of file… negative values are earlier in the file". The clip starts on the keyframe at or before the requested point, so it runs slightly long. Option B (no ffmpeg): play the saved file itself and call `SetMediaInputCursor` to `mediaDuration − N×1000` once `GetMediaInputStatus` reports playing. Option B is my inference from the protocol; I found no project doing it, and the first frame may flash before the seek.
4. `SetInputSettings` `{local_file: <path>}` then `SetSceneItemEnabled: true`. With `restart_on_activate` it starts from the beginning.
5. On `MediaInputPlaybackEnded` for that input (or a safety timer of clip length + 3 s) → `SetSceneItemEnabled: false`. Tell the overlay to show/hide the "REPLAY" frame at the same moments.
6. Log one timeline event; make Undo hide it immediately (`TriggerMediaInputAction … _STOP` + disable).

Things to tell the owner: the replay's sound is a copy of the stream mix from a few seconds ago (his voice, game and Discord), so viewers hear it over the live sound; offer "replay muted" or a lower volume (`SetInputVolume`). The replay itself will appear in later buffer saves and in the watcher's screenshots, so the watcher should be told a replay is showing. *From general OBS knowledge, not verified in this session:* in Advanced output mode the replay buffer uses the recording encoder, so unless recording is set to "use stream encoder" it adds a second AMD encode while the buffer runs. ffmpeg.exe would be a new program on the PC (owner decision; Smart App Control may question an unsigned build) — Option B avoids it.

When a plugin is worth it: only for slow-motion scrubbing or replay of one clean source — exeldro Replay Source or Source Record. Not needed for the brief.

**Q2. Reading the configured buffer length.**
From OBS source (`window-basic-main-outputs.cpp`, tag 30.2.3, verified): Simple mode reads `config_get_int(…, "SimpleOutput", "RecRBTime")` and whether it is enabled from `"SimpleOutput","RecRB"`; Advanced mode reads `"AdvOut","RecRBTime"` and `"AdvOut","RecRB"`. Both write `max_time_sec` (and `max_size_mb`) into the settings of an output of kind `replay_buffer`.
- Primary: `GetProfileParameter("Output","Mode")` → `Simple` or `Advanced` (the `[Output] Mode` key is standard basic.ini layout; I did not see it in a fetched page, so confirm once on the owner's PC), then `GetProfileParameter("SimpleOutput"|"AdvOut","RecRBTime")` and `"RecRB"`. The reply also carries `defaultParameterValue` for when the key was never set.
- Cross-check: `GetOutputList`, find `outputKind == "replay_buffer"`, `GetOutputSettings(outputName).outputSettings.max_time_sec`. The settings are applied when the buffer is configured/started, so this may be empty until the buffer has started once.
- A third-party issue showed a real profile excerpt containing `RecRBTime=20`, consistent with the above.
- Also treat the real duration of each saved file as ground truth (the media source reports `mediaDuration`), because with non-CBR encoders the memory cap `RecRBSize` can shorten the buffer.

**Q3. Which signals work, cheaply, and how to combine them.**
Ranked by reliability per unit cost, from what projects actually ship:
1. Game events (Dota GSI: kills, deaths, streaks, Roshan, match end) — free, exact, used by Segra/WatchDog. Save after a post-event delay (WatchDog), with a per-type cooldown.
2. Explicit intent ("clip that" by talk key or hotkey) — Auto-clipper clips the 30 s before the phrase.
3. Loudness of the owner's mic and of each Discord speaker against that person's own rolling baseline (stream-clipper; Replay Source's dB trigger). Producer already has per-person loudness from the Discord helper, so "all three loud within 3 s" is free.
4. Laughter/shout classification on the same audio (sherpa-onnx AudioSet tagger at ~3 % of one core per stream per the docs figure; YAMNet as an alternative). Better than raw loudness because Dota itself is loud.
5. Chat rate / unique chatters against baseline — only as a booster on a small channel.
6. Vision (the watcher's screenshot + Claude) — most expensive; use to confirm ("is this a win screen / fight?") and to label, not to trigger.
Combining, as others do it: per-signal score in 0–1 → weighted sum with a bonus when two different signal families agree within a few seconds (stream-clipper's combo bonus) → threshold → merge candidates within ~5–7 s → cooldown ~30 s → hard cap per hour. Add a middle tier that the surveyed tools lack but Producer's autonomy levels suit: low score = timeline mark only (free, no file), medium = save replay buffer, high = save + marker + shortlist for recap. Learn the threshold from which clips the owner keeps, deletes or replays (supoclip feeds engagement back the same way). *The three-tier idea and the learning loop are my inference.*

**Q4. How recap generators structure data and prompts.**
I found no established open-source end-of-stream recap generator (three differently-worded searches; OpenTAAI is live chat summarising, screenpipe's `day-recap` is the nearest pattern). What transfers:
- Data: an append-only event log for the session where each line has wall time, stream timecode, recording timecode, type, source (voice / hotkey / panel / GSI / watcher / chat / discord), a small payload, and for automatic events a score and the signals that fired. Counters, trades, clips, markers, scene changes, quotes and watcher notes are all just event types. One folder per stream: `events.jsonl`, `session.json` (start/end, scenes used, per-feature cost), `clips/`, `recap.json`, `recap.md` — mirroring content-ai's `run_###` and ytdl_summarizer's `summary.json` (`metadata` / `summary` / `chapters` / `artifacts`).
- Compute first, write second: totals, durations, win/loss, per-person talk time and laugh counts are calculated in Python; the model only receives the computed facts and a numbered, de-duplicated event list.
- Prompt patterns seen: classify the session type first, then rank (AI-Youtube-Shorts-Generator); ask for a fixed JSON schema with a 0–100 score and a one-sentence reason per pick; have the model cite event indices; JSON mode and low temperature (0.2 in the chapter article); for long inputs chunk with overlap and dedupe; keep the prompt in a versioned file (autoclip).
- Suggested recap schema for Producer: `headline`, `top_moments[]` (event index, why), `chapters[]` (start index, title), `quote_candidates[]` (event index — shown for approval, per the brief), `stats` (copied through, not model-written), `title_ideas[3]`, `social_post_draft`, `notes_for_memory[]` (habit observations that go through the existing Suggest flow).

**Q5. Twitch Create Clip / markers: what is needed; Kick equivalent?**
Twitch (all from dev.twitch.tv reference pages):
- A registered Twitch application (Client ID) and a **user** access token for the owner's own channel. Device Code flow works for a **Public** client with no client secret: `POST https://id.twitch.tv/oauth2/device` with `client_id` and `scopes`; show the owner the `verification_uri`; poll `POST /oauth2/token` with `grant_type=urn:ietf:params:oauth:grant-type:device_code`. Access tokens last about 4 hours; refresh tokens are one-time-use (each refresh returns a new one that must be stored) and expire after 30 days unused. The token belongs in `.env`.
- Create Stream Marker: `POST /helix/streams/markers`, scope `channel:manage:broadcast` (or `user:edit:broadcast`), body `user_id` and optional `description` up to 140 characters. Refused when not live, when VODs are not enabled, on reruns/premieres, and "during the first few seconds of a stream". Returns `id`, `created_at`, `position_seconds`, `description`. Get Stream Markers needs `user:read:broadcast` or `channel:manage:broadcast`.
- Create Clip: `POST /helix/clips`, scope `clips:edit`, `broadcaster_id` required; the reference page lists optional `title` and `duration` (5–60 s, default 30); the guide page describes `has_delay` and says the API captures up to 90 s around the call (about 85 s before, 5 s after) and publishes the last 30 s by default. Returns 202 with `id` and `edit_url` (valid up to 24 h). Asynchronous: confirm with Get Clips; the reference says assume failure after 60 s, the guide says 15 s. Broadcaster must be live with clips enabled.
- Newer endpoints on the same page: Create Clip From VOD (`POST /helix/videos/clips`, scope `editor:manage:clips` or `channel:manage:clips`; `vod_offset` is where the clip **ends**; `title` required) and Get Clips Download (same scopes, 100 requests/minute, returns `landscape_download_url` and `portrait_download_url`). Together these would let Producer cut and fetch a vertical version of a moment after the fact from its own timeline.
- *Inference:* the owner streams through Restream, so the Twitch channel is live as normal and these calls apply; marker positions are Twitch-VOD times, which is why Producer should store its own stream timecode too. Also check that "Store past broadcasts" is on, or markers fail.
Kick: no equivalent. The docs index (docs.kick.com/llms.txt) lists Categories, Users, Channels, Channel Rewards, Chat, Moderation, Livestreams, KICKs, Ads and webhook events — nothing for clips, VODs or markers. The full scope list is `user:read`, `channel:read`, `channel:write`, `channel:rewards:read`, `channel:rewards:write`, `chat:write`, `streamkey:read`, `events:subscribe`, `moderation:ban`, `moderation:chat_message:manage`, `kicks:read`, `ads:read`, `ads:write`. `channel:write` (update livestream metadata) is the only one relevant to this area: it could apply an approved title. For Kick, moments exist only in Producer's own timeline and local replay files.

**Q6. Ideas Producer has not planned** — see D4.

### D4. Feature ideas these projects suggest
1. **Named chapters in the local recording** via `CreateRecordChapter` on match start/end, scene change and each saved moment (Hybrid MP4). Free, no plugin.
2. **Chapter list for the VOD description** generated from the timeline (first line `00:00`), ready to paste into YouTube.
3. **Moment file for editors**: export the night's moments as CSV/EDL so the recording opens in LosslessCut or Resolve with markers in place.
4. **Three-tier moments** (mark / save / shortlist) with a per-hour cap and "why this was clipped" (signals and scores), matching "explain itself".
5. **Post-event delay and cooldown per moment type** (WatchDog), e.g. save 8 s after a teamfight ends.
6. **Squad-laughter detector** on the Discord call without transcription, plus laughs-per-person in the recap and as a tracker.
7. **End-of-stream highlight reel**: stream-copy concat of the top N kept clips into one file (ffmpeg concat demuxer); optional −14 LUFS loudness normalisation (autoclip's target) needs an audio re-encode.
8. **Vertical shorts drafts** from kept clips: gameplay-top / camera-bottom layout from the known scene geometry (Auto-clipper's preset layouts) rather than face tracking; captions from the push-to-talk Whisper model with word timestamps. Always a draft for approval.
9. **Twitch clip after the fact** with Create Clip From VOD + Get Clips Download (portrait version from Twitch itself), if the owner agrees to a Twitch app.
10. **Slow-motion replay** by setting `speed_percent` on the replay source ("replay that in slow-mo").
11. **Replay storage manager**: per-game folders (OBSAutoReplay, obs-replay-folders) and a size cap that deletes unkept clips first (Segra).
12. **"Clip the last N" after the fact**: because the buffer save is the whole buffer, keep the full file for a few minutes so "actually make that 40 seconds" can re-trim without a new save (gpu-screen-recorder's `save-replay <seconds>` idea).
13. **Thumbnail candidates**: for each top moment grab the frame at the peak with ffmpeg and let the designer pick/compose one.
14. **Clip feedback loop**: learn clip thresholds and padding from what the owner keeps, trims or deletes.
15. **Session folder per stream** with resolved settings and costs, so any recap line can be traced to its events.

### D5. ffmpeg recipes worth having
Standard ffmpeg usage; only `-sseof`/`-ss`/`-t` wording was checked against ffmpeg.org this session, the filters are from general knowledge.
- Last N seconds, no re-encode: `ffmpeg -sseof -N -i in.mkv -c copy -avoid_negative_ts make_zero out.mp4`
- Cut a range, no re-encode (keyframe-aligned): `ffmpeg -ss START -i in.mkv -t DUR -c copy out.mp4` (`-ss` before `-i` = fast input seek)
- Join clips, no re-encode (same codec settings): `ffmpeg -f concat -safe 0 -i list.txt -c copy reel.mp4`
- Loudness over time: `ffmpeg -i in.mkv -af ebur128=metadata=1,ametadata=print:key=lavfi.r128.M -f null -` (momentary loudness in 100 ms frames)
- Silence: `-af silencedetect=noise=-35dB:d=0.7`
- Scene changes: `-vf "select='gt(scene,0.4)',showinfo" -f null -`
- One frame at time T: `ffmpeg -ss T -i in.mkv -frames:v 1 -q:v 2 thumb.jpg`; a representative frame: `-vf thumbnail -frames:v 1`
- Vertical with blurred background: `-filter_complex "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=20[bg];[0:v]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2"`

### D6. Low-cost video understanding
No repository I verified publishes a frame-sampling recipe for gameplay; this is inference from the pipelines above. Send text, not video (openshorts: "only the transcript is sent to the LLM"). When a picture is needed, send one frame at the detected peak plus one a few seconds later, at reduced resolution, and ask for an enum answer (clippy's `mood` + `clipWorthy`). Use scene-change detection to choose frames instead of uniform sampling. Local kill-feed detectors run at 4–8 fps on cropped regions (crispy), which shows continuous vision is a local-model job, not an API job.

---
