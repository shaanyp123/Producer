# What other open-source projects can teach Producer

Researched 30 December 2026. This is the summary. The thirteen detailed reports it draws on are in `docs/research/`, one per area, and each lists every project looked at, including the rejected ones.

## How this was done

Thirteen researchers worked in parallel, one per area of Producer. Each searched widely, opened the project pages to confirm that every project exists, and read the source code or documentation of the strongest ones. Between them they considered roughly a thousand projects and opened several hundred.

Limits to know about:

- Star counts and licences are as shown on 30 December 2026.
- GitHub's pages did not show the date of the last change, so "is it still maintained" is stated only where a page said so.
- Anything a researcher could not open is marked unverified in the detailed report.
- Speed and accuracy figures come from the projects themselves or from other people's hardware. Anything that matters needs measuring on the real PC.

## The short version

1. **Nobody has built the whole thing.** Every project that attempts a background AI producer for a human streamer is tiny (0 to 40 stars) and from 2026. The one shipped comparable is commercial (Streamlabs' assistant).
2. **Producer is ahead on the things that are hard to add later:** only the owner can command it, autonomy levels, a memory the owner can read and edit, sandboxed widgets, approval before designs go live, and the stream Confirm click. No open project has all of these.
3. **The research found real faults in Producer's own code.** Two were confirmed by test and the rest by reading the code. They are listed in the next section and should be fixed before new features.
4. **The biggest structural lesson:** every mature automation tool is built as events plus short rules. Producer has half of that. Adding the other half now makes the roughly thirty planned automatic behaviours small and uniform.
5. **Three planned items need a decision from the owner because the facts changed:** the Robinhood price ticker, how to read Kick chat, and the AMD graphics card for speech.

## Faults found in Producer's own code

"Tested" means it was run in this session. "Read" means the code was read and the fault is visible, but it was not reproduced.

**Status, 30 December 2026:** faults 1 to 8 are fixed, each with a test. Fault 5 is fixed by rule, not by reading: pictures of scenes that show a window or screen are not sent unless the owner allows that scene, and a marker on the control panel is recognised exactly. Fault 3 is fixed in the code but still needs a real multi-part request on the owner's PC to confirm it was the cause. Faults 10 and 14 are fixed too (learned mishearings are replaced directly; a log file, a report button and a second-copy check). Still open: 9 (verified updates with rollback) and 13 (exact pins), both of which change how Producer installs and updates and so need the owner's PC in the loop; 11 (telling when a learned item is wrong); and the demotion half of 12, which belongs with the rule-based automatic behaviours.

| # | Fault | How we know | Size of fix |
|---|---|---|---|
| 1 | **Discord: the sound decoder breaks with three or more people.** The library Producer uses (`opusscript`) corrupts its own memory once three decoders exist. This is very likely the unexplained "a fifth of packets would not decode in a three-person call". | Tested. One or two decoders: 0 failures. Three: 250 decoded, 1,250 failed. Two replacement decoders: 0 failures with three and with eight. | Small. Swap one dependency. |
| 2 | Same cause: once the decoder breaks, every packet is counted as "loud", so the **Ignore quiet noise** setting silently stops working in a three-person call. | Read (`discord/helper.mjs`). | Fixed by #1. |
| 3 | **Requests: Producer stops after the first batch of actions.** If the first batch has no errors it never asks Claude whether anything is left. Every comparable project keeps going until the model says it is finished. A likely cause of "it sometimes does only some of the things I asked". | Read (`producer/brain.py`). Not yet reproduced with a real request. | Small, after reproducing. |
| 4 | **Custom widgets: the locked frame can send itself to an outside address.** This breaks the "no network" promise. Low risk today because Claude writes the widgets; higher once widgets show chat or Discord names. | Tested in Chromium 159. A hostile test widget reached an outside server. With one header added to the page, the widget still ran and the request never left. Not yet tested inside OBS itself. | Small. One header on two pages, plus a permanent test. |
| 5 | **Pictures go to Claude with no check on the PC first.** The rule says balances must never be in anything sent to Claude, including pictures. Nothing looks at a picture before it is sent. | Read (`producer/vision.py`), per the researcher. | Medium. See "Seeing the stream". |
| 6 | **The watcher almost never skips a look.** It skips only when a new picture is identical byte for byte, which live video never is. This is the largest avoidable API cost. | Read (`producer/vision.py`). | Small. |
| 7 | **The control panel accepts a request that does not say where it came from.** Requests from other websites are correctly refused. | Read (`producer/server.py`). | Small. |
| 8 | **Talk key: Windows can silently stop sending key events** to a program that responds slowly. If that happens mid-hold, Producer never sees the release and records to its 90-second limit. Producer checks the key's real state only after a release event arrives. | Read (`producer/voice.py`); the Windows behaviour is in Microsoft's documentation. | Small. Check the key's state for the whole hold. |
| 9 | **The updater installs the newest files on the branch without verifying them,** and swaps files one at a time. An interrupted update can leave a mix of versions, and nothing rolls back automatically. | Read (`producer/updater.py`). | Medium. |
| 10 | **Learned mishearings are only a hint to the speech engine.** Producer does not replace "def counter" with "deaths counter" itself. | Read (`producer/voice.py`, `memory.py`). | Small. |
| 11 | **Nothing tells Producer a learned item is wrong,** and learned items are listed newest first, which reshuffles them on every new item and defeats prompt caching. | Read (`producer/memory.py`). | Small to medium. |
| 12 | **Autonomy promotion is quick and one-way.** Three yeses in a row earn the offer, even within ten minutes of one stream, and an undo never moves a behaviour back down. | Read (`producer/autonomy.py`). | Small. |
| 13 | Dependencies are not pinned to exact versions. Under Smart App Control a brand-new build of a library can be blocked where last month's ran. | Read (`requirements*.txt`). | Small. |
| 14 | Nothing is written to a log file, and a second copy of Producer fails with a confusing message instead of saying it is already running. | Read. | Small. |

Not faults today, but rules to keep as features are added:

- **Every route that can start a stream must go through Confirm.** Today Producer only sends the direct start and stop requests. OBS has other routes: hotkeys, plugin commands, any "output" start, and the overlay page itself if its permission level in OBS is raised. None is exposed now. The overlay's permission level should be checked at start-up.
- **Never pass OBS's stream settings to Claude or a log.** They contain the stream key.

**Built since, 31 December 2026:** private warnings (talking while muted, stream health with its cause, black picture), "clip that" and instant replay, a list of named events, and Dota's game data (record, K/D/A, buyback, Roshan and Aegis timers). None of it has run on the owner's PC yet.

## Decisions the research changes

### Robinhood live prices

- Robinhood now has an official connection for AI tools, but it is **not read-only**. Connecting grants read access to every account, balance, position and account number, and includes order tools. There is no quotes-only option.
- Robinhood's customer agreement (revised 18 December 2026) says its market data must not be published to anyone else. An on-stream ticker fed by Robinhood would break that by any route.
- No free or cheap provider licenses real-time stock and options quotes for a public stream. The cheapest plan found with that right starts at $333 a month.
- The one free thing explicitly allowed on video broadcasts is TradingView's own widgets: delayed stock prices, their branding stays visible, no options.

**Recommendation:** on stream, use the TradingView ticker for named stocks plus the trades and levels spoken to Producer, which need no licence. For private price alerts in the control panel, use a free data provider that needs only a key and no brokerage login (Alpaca's free plan). Do not connect Robinhood.

### Reading Kick chat

- Twitch chat can be read with no app and no sign-in. Tested live: it worked, including first-message flags and sub and raid notices. It does not include follows.
- Kick's unofficial chat feed broke for every tool in October 2026 and will break again. Tested live: the old details are dead and the current ones work. Producer must look them up fresh each time, never store them.
- Kick's official route only delivers to a public web address, so it cannot reach a home PC without a relay.
- Restream's chat connection officially carries both Twitch and Kick. It needs a Restream developer app. Whether the free plan may use it is unconfirmed.

**Recommendation:** start with the zero-setup route for both. Add Restream as the dependable Kick source once the app exists, and dedupe between the two so a Kick break degrades quietly.

### Speech-to-text and the AMD card

- A different kind of engine, **Parakeet**, runs on the processor at about 30 times real time on a chip close to this one, with a lower error rate than the largest Whisper model. Most open-source dictation apps added it in 2025 and 2026.
- There is no dependable way to use the AMD card for speech on Windows. The one working route needs a compiler to install and is known to crash alongside capture tools such as OBS.
- With Parakeet the card is not needed, even for three Discord voices.

**Recommendation:** measure Parakeet against the current engine on the real PC with 30 to 50 recorded real commands, then switch if it wins. Trade-offs: about a 640 MB download, numbers may come out as words (test with trade prices), and vocabulary hints are replaced by a correction step.

## Area by area

Each section names the projects most worth knowing and what to take from them. Licence matters: Producer's repo is public and has no copyleft code, so GPL and AGPL projects can be studied for ideas or run alongside as separate programs, but their code must not be copied in.

### 1. Structure: events and rules

Detailed report: `research/13-whole-systems-and-helpers.md`, `research/01-obs-automation.md`

| Project | What to take |
|---|---|
| [Home Assistant](https://github.com/home-assistant/core) (design only) | One event bus, one state store that announces changes, one registry of actions. Rules are trigger, conditions, actions, with a run mode. |
| [Advanced Scene Switcher](https://github.com/WarmUpTill/SceneSwitcher) (GPL, ideas only) | The best rule vocabulary: "true for at least N seconds", "only when the result changes", per-rule pause, 48 kinds of condition. A ready checklist of free signals. |
| [Streamer.bot](https://streamer.bot/features) (closed) and [Firebot](https://github.com/crowbartools/Firebot) (GPL) | Both converge on the same shape. Firebot adds alert queues, "simulate event" buttons and event sets. |
| [altoncheng/ai-co-streamer](https://github.com/altoncheng/ai-co-streamer) (MIT) | One small tested policy decides "should I act now?": cooldown, drop a moment after a few seconds, wait for a natural pause. The model only fills in content and may answer "pass". |
| [scottfalconer/Producer](https://github.com/scottfalconer/Producer) (MIT) | Silence as the default output; a ledger of public actions with receipts; never blindly retry an uncertain action. |
| [thunlp/ProactiveAgent](https://github.com/thunlp/ProactiveAgent) | Measured result: about half of unprompted suggestions are unwanted without a second gate. Treat "ignored" as a signal. |
| [NOALBS](https://github.com/NOALBS/nginx-obs-automatic-low-bitrate-switching) (MIT) | The debounce shape for automatic scene changes: several confirmations to leave the good state, instant return, never act from a scene outside a list. |

What Producer gains: each planned automatic behaviour becomes a short rule with an autonomy level; "why did you do that?", undo, the activity log and the spending meter attach once to the rule runner; a pasted Activity log becomes a replayable test.

### 2. OBS control

Detailed report: `research/01-obs-automation.md`

| Project | What to take |
|---|---|
| [Tom-R-Main/OBS-MCP](https://github.com/Tom-R-Main/OBS-MCP) (MIT) | Guard every route to the stream, not one request. Black and frozen picture from 96-pixel screenshots once a second, ignoring spinners. Pass, fail or **unknown** for checks. |
| [itznan/obs-mcp](https://github.com/itznan/obs-mcp) (GPL) | Keep the last 100 OBS events as cheap context. A few broad tools beat 150 narrow ones for a fast model. |
| [obs-websocket](https://github.com/obsproject/obs-websocket) and [obs-browser](https://github.com/obsproject/obs-browser) (official) | OBS reports the mic's raw level even while muted, so "talking while muted" needs no extra listening. The overlay page can hear scene changes directly. The replay buffer's length is readable from the profile. |
| [worxbend/obs-stats](https://github.com/worxbend/obs-stats) (MIT) | Stream-health alerts on rate, not totals, with a cooldown, and three separate causes: internet, encoder, or the game starving OBS. |
| [meet-cam-switcher](https://github.com/Pimvandermeer/meet-cam-switcher) | Five knobs for any automatic switch, and "the owner's manual choice pauses automation". |
| [takecheck](https://github.com/z00mggwp/takecheck) (GPL, archived) | A tested threshold table: muted-while-talking 2 s, black picture 4 s, frozen 1 min. |
| [exeldro plugins](https://github.com/exeldro) (GPL, run alongside) | Downstream Keyer puts the overlay over every scene with no per-scene setup. Replay Source gives slow motion. |

### 3. Speech-to-text and the talk key

Detailed report: `research/02-speech-to-text.md`

| Project | What to take |
|---|---|
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache-2.0) | One install for Parakeet, voice detection, keyword spotting, speaker identification and sound tagging. Has a Windows build for Python 3.12. |
| [onnx-asr](https://github.com/istupakov/onnx-asr) (MIT) | The simplest way to compare engines on the real PC, and the source of the speed figures on near-identical hardware. |
| [Handy](https://github.com/cjpais/Handy) (MIT) | About 100 lines of fuzzy correction against known names, combining spelling distance and sound-alike matching. |
| [OpenWhispr](https://github.com/OpenWhispr/openwhispr) (MIT) | Talk-key design: the key handler does nothing but queue, and stale key state is repaired against Windows. "The fifty words you get wrong beat five hundred you don't." |
| [Silero VAD](https://github.com/snakers4/silero-vad) (MIT) | Replace the loudness gate for background listening with a speech detector. Producer already has it installed inside faster-whisper. |
| [voiceio](https://github.com/Hugo0/voiceio) (MIT) | Fixed "heard, meant" replacements applied after transcription; rank hint words by use and cap near 35. |

Extra idea: keyword spotting can run exact-phrase trackers with no transcription and no Claude call.

### 4. Discord voice

Detailed report: `research/03-discord-voice.md`

| Project | What to take |
|---|---|
| [opus-decoder](https://github.com/eshaz/wasm-audio-decoders) (MIT) | The replacement for the broken decoder. No file for Smart App Control to block. Decodes straight to the format speech-to-text wants. |
| [Craig](https://github.com/CraigChat/craig) (ISC) | The most field-proven recorder. Tell Discord's server not to send the soundboard bot's audio at all. Stop and say so after five failed recoveries. |
| [Snazzah/davey](https://github.com/Snazzah/davey) (MIT) | Producer's pinned version is current and patched. It offers per-person counters Producer does not use yet. |
| [stenos](https://github.com/Stiven-Gjekaj/stenos) (GPL, ideas only) | The strictest consent model: refuses to start if it cannot post its notice; a per-person opt-out removes their audio and lines. |
| [discord-scribe](https://github.com/Fishb0ness/discord-scribe) (MIT) | The closest project to the planned pipeline, including sending only text to Claude. |
| Discord's local connection (several small projects) | Who is in the call and who is speaking, with no bot in the server. A free fallback, and it solves "the owner does not own the server" for the cheap features. |

Discord's rules worth reading before transcription is switched on: the developer policy never mentions voice, but it forbids using data "to profile Discord users, their identities, or their relationships". Features such as "who gets blamed" sit close to that wording. Voice receive is also officially unsupported and can break without notice.

### 5. The brain: understanding requests

Detailed report: `research/04-voice-agents.md`

| Project | What to take |
|---|---|
| [hassil](https://github.com/OHF-Voice/hassil) (Apache-2.0) | Sentence templates filled from live widget, scene and source names. Common commands cost nothing, take no time and work offline. Each template doubles as a test. |
| [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz) (MIT) | Fuzzy matching of names before Claude is asked. |
| [Willow Auto Correct](https://github.com/toverainc/willow-autocorrect) (Apache-2.0) | Learn from success: when a request worked and was not undone, a close match next time runs locally for free. |
| [openai-realtime-agents](https://github.com/openai/openai-realtime-agents) (MIT) | Move to the stronger model automatically for multi-part requests, instead of a manual switch. |
| [tau2-bench](https://github.com/sierra-research/tau2-bench) (MIT) | Grade by the resulting state, not which tools were called, and run each case several times. "Sometimes" faults need repeats to show. |
| [Neuro SDK](https://github.com/VedalAI/neuro-sdk) (MIT) | Validate, acknowledge, then execute. Offer a narrowed "did you mean A or B?" with throwaway context. |
| Prompt-injection design patterns ([summary](https://simonwillison.net/2025/Jun/13/prompt-injection-design-patterns/)) | Producer already uses the two strongest patterns for trackers and the watcher. Do not rely on detector models: measured bypass rates are 71 to 100 percent. |

For "smaller on the top and bottom": the model had only overall size to choose from. The planned knobs fix it at the root. In the meantime, show the guess with a one-click "I meant the other thing".

### 6. Memory, learning and autonomy

Detailed report: `research/05-memory-learning.md`

| Project | What to take |
|---|---|
| [Hermes Agent](https://github.com/NousResearch/hermes-agent) (MIT) | The most-used open assistant of 2026 runs on about 3,500 characters of curated memory plus keyword search. Scan every write for injection and invisible characters. |
| [Mastra observational memory](https://mastra.ai/docs/memory/observational-memory) | A compact text memory beat their own database retrieval. Keep the block stable so it can be cached. |
| [ACE](https://github.com/ace-agent/ace) (Apache-2.0) | Helpful and harmful counters on every learned item. |
| [Graphiti](https://github.com/getzep/graphiti) (Apache-2.0, ideas only) | Supersede, do not overwrite: keep "you used to prefer X, since this date Y". |
| [Danm72's habit miner](https://github.com/Danm72/home-assistant-automation-suggestions) and [TaraHome](https://github.com/TaraHome/taraassistant-public) (MIT, Apache-2.0) | Simple counting turns an action log into "want a routine?". Dismissed suggestions never come back. |
| [OWASP Agent Memory Guard](https://github.com/OWASP/www-project-agent-memory-guard) (Apache-2.0) | Quarantine instead of silent drop, protected keys, daily snapshots with rollback. |
| Coding-agent permission systems (Claude Code, Codex, Cline) | Trust is earned per specific pattern, not per family. If a check cannot complete, the action does not run. |

Findings: no vector database is needed at this scale. No open project automates promotion between autonomy levels with demotion on undo, so Producer is ahead here and the detailed report proposes a design.

### 7. Overlays and designed widgets

Detailed report: `research/06-overlays-generative-ui.md`

| Project | What to take |
|---|---|
| [EBU OGraf](https://github.com/ebu/ograf) (MIT) | The broadcast industry's open standard. A graphic declares its data, its adjustable settings and its named actions. This is the model for knobs and reactions. |
| [StreamElements widget format](https://docs.streamelements.com/overlays/custom-widget) | Direct precedent for knobs: field types for colour, slider, toggle and dropdown, with the control form generated from the list. |
| [NodeCG](https://github.com/nodecg/nodecg) (MIT) | A revision number on shared state, and discard saved state that no longer fits after an update. |
| [MCP Apps](https://github.com/modelcontextprotocol/ext-apps) (Apache-2.0) | A theme message of colour and font variables applied live. The security lesson in fault #4. |
| [Moveable](https://github.com/daybrush/moveable) (MIT) | The library for drag-to-place, with snapping and guides. |
| [web-codegen-scorer](https://github.com/angular/web-codegen-scorer) (MIT) | Check a generated widget for errors and overflow before the picture review, then allow one repair. Producer currently hides widget errors from the designer. |

Themes: name colours by role (accent, danger, surface), not by colour. Producer's current "green" and "red" variables are why "make everything red tonight" would read wrongly.

### 8. Seeing the stream

Detailed report: `research/10-vision-watcher.md`

| Project | What to take |
|---|---|
| [OpenRecall](https://github.com/openrecall/openrecall), [Windrecorder](https://github.com/yuka-friends/Windrecorder) (AGPL and GPL, ideas only) | A local glance every 3 seconds with a similarity threshold is the common default. Windrecorder's list of window titles it refuses to record seeds the privacy guard. |
| [PySceneDetect](https://github.com/Breakthrough/PySceneDetect) (BSD) | Compare change to the recent average, so "the game is moving" differs from "the layout changed". |
| [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) (MIT) | Away detection: a small face detector on the processor, checked every 2 seconds. |
| [winocr](https://github.com/GitHub30/winocr) (MIT), [RapidOCR](https://github.com/RapidAI/RapidOCR) (Apache-2.0) | Reading on-screen text on the PC in tens of milliseconds, using Windows' built-in reader first. |
| [gitleaks](https://github.com/gitleaks/gitleaks) rules (MIT) | Patterns for keys and secrets. |
| [smartcrop.js](https://github.com/jwagner/smartcrop.js) (MIT) | An importance map for "is this widget covering something that matters". |

The staged privacy guard, cheapest first: risk level from OBS's own scene data; a fixed marker on the control panel so "the panel is on stream" is an exact match; a change check on a small copy; on-PC reading of changed regions on risky scenes; pattern rules including a match against the first and last characters of Producer's own keys; then Claude only for unclear cases, with matches blacked out. A frame where a money rule fired never leaves the PC.

A small local AI vision model is not practical as an always-on watcher beside a game on this hardware.

### 9. Clips, replay and recap

Detailed report: `research/09-clips-replay-recap.md`

| Project | What to take |
|---|---|
| OBS's own instant-replay script | The reference method: save the buffer, point a media source at the file, show it. Nothing to install. |
| [clippy](https://github.com/hamzaskewl/clippy) (MIT) | Cheap detector, then a small-model judge with a three-field answer, then action, with a budget stop. |
| [WatchDog](https://github.com/thrtn70/WatchDog), [Segra](https://github.com/Segergren/Segra) (GPL, ideas only) | Clip on official game data, not vision. Wait a few seconds after the event so the aftermath is in the clip. |
| [sherpa-onnx sound tagging](https://github.com/k2-fsa/sherpa-onnx) | Laughter and shouting detected on the processor with no transcription. |
| [autoclip](https://github.com/artbyjazi/autoclip) (MIT) | The model returns line numbers, never timestamps. Keep prompts as versioned files. |

Replay audio can be set to reach the stream only, and Producer can check that setting before every replay. Twitch clips and markers need a Twitch app. Kick has no clip or marker route. No mature open-source end-of-stream recap generator exists.

### 10. Dota 2 and other games

Detailed report: `research/07-game-integration.md`

| Project | What to take |
|---|---|
| [Dotabod](https://github.com/dotabod/backend) (AGPL, ideas only) | The blueprint. How to tell a real match from spectating; match id as the "already handled" marker; what to do when the player leaves early; Roshan and Aegis timing including Turbo and pauses. |
| [antonpup/Dota2GSI](https://github.com/antonpup/Dota2GSI) | The full list of what Dota reports. Buyback cost and cooldown are in the feed, so buyback needs no voice. |
| [Aurora](https://github.com/Aurora-RGB/Aurora) (MIT) | One listener, many games, one "new state" event. The shape for supporting other games without rewrites. |
| [Lexogrine HUD Manager](https://github.com/lexogrine/hud-manager) | A "run test data" button that replays a recorded match, so widgets can be tested without playing. |
| [AutoSplit](https://github.com/Toufool/AutoSplit) (GPL, ideas only), [ScoreSight](https://github.com/occ-ai/scoresight) (MIT) | For games with no data feed: reference images with a mask and threshold, or draw a box on a number and read it. |

Setup cost for Dota's feed: one small file in the Dota folder, one Steam launch option, restart Dota. It may cost a little frame rate. Queueing is not visible in the feed.

### 11. Chat and alerts

Detailed report: `research/08-chat-and-alerts.md`

| Project | What to take |
|---|---|
| [Social Stream Ninja](https://github.com/steveseguin/social_stream) (GPL, run alongside or ideas) | One message shape for every platform. Skip the duplicate when two routes report the same event. |
| [Restream Chat++](https://github.com/EthanSK/restream-chat-plus-plus) (MIT) | One small codebase implementing all three routes, including Twitch sign-in with no stored secret. |
| [Firebot](https://github.com/crowbartools/Firebot) (GPL, ideas only) | Alerts in a queue so they never overlap. "First message ever" and "first message this stream" as separate signals. |
| Several small chat-spike detectors (MIT) | One recipe: messages per 10 seconds against a rolling middle value, a minimum count, a cooldown. On a small channel, chat should only boost other signals. |

Twitch polls need affiliate status; a chat-vote poll works for anyone and across both platforms.

### 12. Markets

Detailed report: `research/11-markets.md`

| Project | What to take |
|---|---|
| [Tradr](https://github.com/madmatt112/tradr) (Apache-2.0), [LuxAlgo trade-journal](https://github.com/LuxAlgo/trade-journal) (MIT) | Store a position as a list of entry and exit fills. Producer's single entry and exit cannot express "sold half". |
| [w4jnl/trading-journal](https://github.com/w4jnl/trading-journal) (Apache-2.0) | A private session guardrail that reminds, quoting the owner's own earlier rule. The model sees only derived numbers. |
| [live-market-ticker](https://github.com/desvon7/live-market-ticker) (no licence, ideas only) | Dim stale prices, label live or delayed or closed, never invent a value. |
| [uPlot](https://github.com/leeoniya/uPlot) (MIT) | If the results curve needs axes. A plain drawn line is the first choice. |

Small faults in the current model: an expiry stored as "1/17" has no year, and "four fifty" is 450 as a strike but 4.50 as a price.

### 13. Windows: install, update, security, cost

Detailed report: `research/12-windows-app-plumbing.md`

| Project | What to take |
|---|---|
| [uv](https://github.com/astral-sh/uv) (MIT or Apache-2.0) | One program that installs exact, locked versions. Anki, InvokeAI and ComfyUI's desktop app all moved to it. |
| [tufup](https://github.com/dennisvang/tufup) (MIT) | The reference safe updater: the app carries a public key and installs only what is signed by a key kept off the download site. |
| [SignPath Foundation](https://signpath.org/terms) | Free code signing for open-source projects. Needs a licence file and releases, which Producer lacks. |
| [Home Assistant diagnostics](https://contributors.home-assistant.io/core/integrations/diagnostics/) | The model for a "Copy diagnostics" button with secrets removed. |

Smart App Control judges every unsigned file by whether Microsoft already knows that exact file. That is why exact pinning matters.

Cost levers, largest first: fewer watcher looks, small outputs, right-sized pictures, confirm the watcher's cached instructions are long enough to be cached at all.

## Ideas that are not in the plan yet

Highest value first, across all areas.

1. **Hold tips and suggestions for a natural pause** (death screen, queue, post-game), and drop a "moment" that is more than a few seconds old.
2. **A panic button:** one key or panel button pauses every automatic behaviour and cancels anything pending.
3. **React to going live:** when the owner starts the stream, offer the start routine. Same for ending and the recap.
4. **Automatic Roshan, Aegis and buyback** from Dota's own feed, with voice as the backup.
5. **A minimap, draft and queue cover** against stream sniping, drawn by the overlay.
6. **Squad laughter as a moment signal,** with laughs per person in the recap.
7. **Learned shortcuts:** a request that worked and was not undone runs locally next time.
8. **"Make this a test" on an Activity line,** so real requests become the regression set.
9. **Self-repair:** reload the overlay when its heartbeat stops; reset a frozen webcam.
10. **A setup review screen** with a Fix button per item.
11. **Named chapters in the local recording** at match start, scene change and each moment.
12. **A session guardrail for trading,** private, quoting the owner's own rule.
13. **Two clocks on every logged moment:** stream time and recording time.
14. **Game detection from the running program,** to pick the layout before any game data arrives.
15. **Per-stream spending cap** beside the monthly one.
16. **A call health line** in the panel: received, lost, failed, per person.

> **Built since, 1 January 2027:** Parakeet speech engine (optional), Discord transcription for trackers, chat (Twitch with no sign-in, Kick through Restream, Twitch sign-in for followers, markers, clips and title), reminders, the pre-stream check, the end-of-stream recap, the fast on-PC path for plain requests with misheard-name correction, and routines with switch-off-on-undo (fault 11, for routines). Still open: faults 9 and 13 (verified updates, exact pins), knobs/themes/drag-to-place for designed widgets, the regression set from real requests, and markets.

> **Markets, decided 1 January 2027:** TradingView ticker built; private price alerts skipped at the owner's word (no Alpaca account). Also built: automatic Dota clips, MIT licence.

> **Built 1 January 2027 (later):** themes and knobs for designed widgets; fault 9 (exact-version install, undo notes, automatic undo of an update that won't start, a go-back button); fault 13 (working parts held at their installed versions through a constraints list written on this PC, instead of hand-picked pins). start.bat changes are untested on Windows.

## Suggested order of work

1. **Fix what is broken.** Faults 1 to 8, each with a test that proves it. This closes two of the four open problems in the brief.
2. **Build the test set from real requests,** so later changes can be shown to help.
3. **Add the event bus, state store and rule runner,** and move the existing automatic behaviours onto it.
4. **Free local signals:** talking while muted, stream health, black and frozen picture, the smarter watcher gate, the on-PC privacy check.
5. **Speech:** measure Parakeet, add direct replacement of learned mishearings and the fuzzy name pass, and the local fast path for common commands.
6. **Discord transcription,** now that the decoder is fixed, with the stricter consent pieces.
7. **Dota's data feed** and the game-events layer.
8. **Knobs, themes and reactions** for designed widgets; drag to place.
9. **Clips, replay and recap.**
10. **Chat,** then markets.
11. **Install and update hardening:** exact pins, verified updates with rollback, log file, diagnostics button.

## Decisions for the owner

- **Robinhood:** accept the recommendation above, or connect it privately knowing it is not read-only.
- **Kick chat:** create a Restream developer app, or rely on the route that can break.
- **A Twitch app:** needed for follows, markers, clips, title changes and predictions.
- **New installs:** a different sound decoder for the Discord helper (small, automatic), the Parakeet engine, on-PC text reading, a face detector.
- **Dota:** let Producer write one file into the Dota folder and add a Steam launch option.
- **Recording format:** switch OBS to Hybrid MP4 if named chapters are wanted.
- **Discord profiling rule:** read the wording before per-person features are built.
- **A licence file for the repo:** required for free code signing later.
- **Tools to run alongside,** each a separate install: Advanced Scene Switcher, Downstream Keyer, Streamer.bot.

## The detailed reports

| File | Area |
|---|---|
| `research/01-obs-automation.md` | OBS control and automation |
| `research/02-speech-to-text.md` | Speech-to-text and the talk key |
| `research/03-discord-voice.md` | Discord voice |
| `research/04-voice-agents.md` | Understanding requests |
| `research/05-memory-learning.md` | Memory, learning and autonomy |
| `research/06-overlays-generative-ui.md` | Overlays and designed widgets |
| `research/07-game-integration.md` | Dota 2 and other games |
| `research/08-chat-and-alerts.md` | Chat and alerts |
| `research/09-clips-replay-recap.md` | Clips, replay and recap |
| `research/10-vision-watcher.md` | Seeing the stream |
| `research/11-markets.md` | Markets |
| `research/12-windows-app-plumbing.md` | Windows install, update, security and cost |
| `research/13-whole-systems-and-helpers.md` | Whole-system comparisons and everything else |
| `research/repro/` | The small scripts behind the two tested faults |
