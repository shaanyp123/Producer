# 07 — Game data integration for streams (Dota 2 first, then everything else)

Method: every repo below was opened with web fetch unless marked **unverified**. GitHub pages did not render last-commit dates in this environment, so "date n/s" means "not shown", not "old". Star counts are as displayed on the fetched page (Dec 2026). Producer today has no GSI code at all (grep of the repo found none), so everything here is new ground.

License warning up front: **Dotabod is AGPL-3.0** (both repos; the frontend README says MIT but its LICENSE file is AGPL-3.0). Study it, do not copy code.

---

## A. Top picks

### 1. Dotabod backend — https://github.com/dotabod/backend — 50 stars / AGPL-3.0 / TypeScript (Node) / 3,778 commits, active (a file dated 2026-09 in the sister repo)
**What it is.** The open-source Dota 2 streamer tool: GSI-driven overlays, blockers, Twitch predictions, MMR tracking, Roshan/Aegis timers, chat announcers and commands. It is a hosted cloud service (Express + Socket.IO + Redis + MongoDB + Supabase behind Nginx), not a local app.

**How it works (read from source).**
- *Ingest* (`packages/dota/src/dota/gsi-ingress.ts`, `gsi-server.ts`): Dota POSTs JSON to `/`. Fast path only accepts `POST /`, `Content-Type: application/json`, a positive `Content-Length` ≤ `GSI_BODY_LIMIT = 1024*1024`, strips a UTF-8 BOM, never logs parse errors (the body contains the auth token). Token is then validated. A 15 s timer (`STALE_OVERLAY_CHECK_INTERVAL_MS`) clears the overlay with a `GSI_STALE` block if packets stop.
- *Events from diffs*: each packet is turned into path-named events (`map:game_state`, `map:win_team`, `map:paused`, `player:deaths`, `player:kill_list`, `player:killstreak`, `hero:alive`, `hero:smoked`, `hero:id`, `hero:name`, plus `event:<type>` for the `events[]` array: `roshan_killed`, `aegis_picked_up`, `aegis_denied`, `bounty_rune_pickup`, `tip`, `chat_message`, generic) and one `newdata` event per tick. `events[]` entries are de-duplicated (`select-new-events.ts`, a `seenEventKeys` set) because Dota resends them.
- *"Am I really in a match?"* (`lib/is-playing-match.ts`, `is-spectator.ts`): `player.activity === 'playing'` AND not spectator (`player.team_name === 'spectator'` or a `team2` key inside `player`) AND not arcade/hero demo (`map.customgamename`).
- *Phase → blocker* (`lib/consts.ts`, `gsi-handler.ts` `setupOBSBlockers`): `HERO_SELECTION` → `picks`; picking with `hero.id > 0` but empty name → `strategy`; name starting `npc_` → `strategy-2`; `PRE_GAME` and `GAME_IN_PROGRESS` → `playing` (minimap blocker); draft states → `draft`; `INIT` and `POST_GAME` → none (`unblockAll`). Last value is cached (`blockCache`) so only changes are emitted.
- *Match start* (`openBets`): needs `player.activity=='playing'`, `map.win_team=='none'`, non-empty `hero.name`, `map.matchid` truthy and not `'0'`, and no open row for that match. It stores `playingTeam`, `playingHero`, then `matchId` last (matchId doubles as the "already handled" marker). The Twitch prediction is opened after the stream delay.
- *Match end / win-loss* (`map.win_team.ts`, `closeBets`): when `map.win_team` becomes `radiant`/`dire` (ignores `'none'`, which is also what a mid-game reconnect reports) and the packet's matchid equals the tracked one, compare with my team (`player.team_name`, with stored `playingTeam` as backup). Fallback: if state reaches `INIT`/`POST_GAME` while a match is still tracked, call `closeBets()` anyway. If there is still no winner (player left before the Ancient fell), `checkEarlyDCWinner` asks Valve's game coordinator for the outcome: `MAX_RETRIES = 5`, `RETRY_DELAY = 30_000`; if unresolved it flags the match for **manual resolution** and reminds the streamer later. All-zero scores → "not scored", prediction refunded. `closedMatchId` guards against double-closing.
- *Roshan* (`event.roshan_killed.ts`): on the event, `minS = 8*60 - gameTimeDiff`, `maxS = 11*60 - gameTimeDiff` where `gameTimeDiff = map.game_time - event.game_time` (corrects for reconnects); Turbo (`game mode 23`) halves both; stores count + min/max clock times. *Aegis* (`event.aegis_picked_up.ts`): `5*60 - gameTimeDiff`, copies `event.snatched`. `map:paused` is pushed to the overlay so timers freeze. Their own feature doc notes GSI does not report the Aegis holder dying, so the icon just runs 5 minutes.
- *Per-tick checks* (`newdata.ts`): late Midas, passive TP, Power Treads mana saved, neutral-item tier timers; each debounced. *On death* (`player.deaths.ts`): first-blood detection (my team score 0, enemy 1) and "died holding an unused Wand/Faerie Fire/Cheese/Mek…" (inventory item with ≥10 charges or castable, cooldown 0).
- *Stream delay* (`get-stream-delay.ts`): every chat line and prediction action is delayed by the streamer's configured delay + `GLOBAL_DELAY = 7000` ms so nothing spoils what viewers have not seen yet.
- *Predictions*: open at match start, close on result, refund when not scored; "prediction already active" is treated as track-only.
- *Extra data it cannot get from GSI*: lobby type / game mode / other players via Steam Web API `IDOTA2MatchStats_570/GetRealtimeStats/v1/?server_steam_id=…` — which needs a bot Steam account logged into the game coordinator (`packages/steam`), retry 35× at 5–10 s. Win probability comes from STRATZ and only for top-100 Immortal games.
- `packages/clip-processor-py`: Python + OpenCV template matching + Tesseract to read hero portraits and player names from Twitch clips (a vision fallback for what GSI hides).

**Lesson for Producer.** This is the blueprint for section 7 (Dota) and the game-state half of section 2 (scene switching). Adopt: the diff-to-named-events pattern; the three-part "in a real match" test; matchId as idempotency key; `win_team` + POST_GAME fallback + "ask me" fallback for early leaves (Producer's version of manual resolution is a private panel question "Did you win game X?" — fits the Suggest level); Roshan/Aegis maths including Turbo and pause; event de-dup; stale-GSI clearing; a single "stream delay" setting applied to anything that goes to chat.
**Use as:** (b) pattern to re-implement. **Caveats:** AGPL — no code copying. Cloud architecture (Redis/Mongo/Supabase) is irrelevant for a one-PC app; Producer can do the same in one Python module and has zero network latency for blockers.

### 2. Dotabod frontend — https://github.com/dotabod/frontend — 29 stars / AGPL-3.0 (LICENSE file) / Next.js / 2,503 commits, active
**What it is.** Dashboard + the OBS browser-source overlay. `features.md` is the best single list of what a Dota streamer tool does.
**Mechanisms worth knowing.** Pick blocker has phases (fully hidden while picking → partly hidden after an unlocked pick → own hero shown once locked → removed in strategy → all revealed when everyone locked). Minimap blocker is a semi-transparent image with options for minimap size, left/right side, battle-pass HUD and opacity. Queue blocker draws a fake main menu over the "Finding match" text and the Play button timer. Roshan timer shows red for the 8-minute minimum, then yellow for the 3-minute window. Notable-players strip shows for 2 minutes. Optional scene switcher needs three exact scene names (`[dotabod] blocking minimap`, `[dotabod] blocking picks`, `[dotabod] game disconnected`) and the browser source set to "Advanced access" — *inference:* that means it switches scenes from inside the browser source via OBS's page API, not obs-websocket (I could not open the hook file).
**Lesson.** A ready feature checklist and UX for blockers. **Use as:** (d)/(b). **Caveats:** AGPL.

### 3. antonpup/Dota2GSI — https://github.com/antonpup/Dota2GSI — 238 stars / license file present, type n/s / C# / topic page says updated Feb 2024
**What it is.** The most complete field reference for Dota GSI. **Why it matters:** its README enumerates every node. For the *local player* it lists: Map (matchid, game_time, clock_time, daytime, radiant/dire score, game_state, paused, win_team, customgamename, ward cooldown, roshan state fields), Player (kills, deaths, assists, last hits, denies, kill_streak, kill_list, team, gold incl. reliable/unreliable, GPM, XPM, net worth, wards, runes, stacks…), Hero (id, name, level, alive, respawn_seconds, **buyback_cost, buyback_cooldown**, health/mana, silenced/stunned/hexed/smoked…, Scepter/Shard, talents), Abilities, Items (inventory, stash, teleport, neutral; cooldown, charges, can_cast), Events (type, game_time, player id, snatched, tip amounts, bounty values), plus `previously`/`added`. It states: the game "will only expose local player's information when playing a game"; all-player data, buildings, draft, couriers, minimap etc. are for spectating. It also lists ~90 derived events (HeroDied, HeroRespawned, TeamVictory, GamePaused, RoshanStateChanged, InventoryItemAdded…) — a good menu of what to derive.
**Lesson.** Buyback does not need voice: `hero.buyback_cost`, `hero.buyback_cooldown` and `player.gold` give "buyback ready / on cooldown / can't afford" automatically. **Use as:** (d) field reference. **Caveat:** C#, licence unclear.

### 4. GSI config + Valve rules (from xzion/dota2-gsi, MrBean355/dota2-gsi wiki, stream-deck-plugins-dota-2, Overwolf docs)
- File: `…\steamapps\common\dota 2 beta\game\dota\cfg\gamestate_integration\gamestate_integration_<name>.cfg` (create the folder if missing). Contents: `uri` (e.g. `http://127.0.0.1:<port>/`), `timeout` (retry wait, 5.0), `buffer` (batch window, 0.1–0.5), `throttle` (min gap between posts, 0.1–0.5), `heartbeat` (post even if nothing changed, 10–30), an `auth { token }` block echoed in every payload, and a `data` block of 0/1 switches (`provider map player hero abilities items events buildings league draft wearables minimap roshan couriers neutralitems`).
- **Launch option `-gamestateintegration` is required** — "as of the March 11, 2022 patch" (stream-deck plugin README; Overwolf's docs say the same and detect it by reading the process command line). MrBean355's wiki relays Valve's note that GSI "may have a negative impact on the game's framerate".
- Dota must be restarted after the cfg changes (z331225718/dota-helper README).
- Policy: I found no Valve page that forbids GSI; it is Valve's own feature and only exposes what the player can already see. What Valve has acted against is tools exposing *other players'* hidden info (Feb 2023 patch blocking profile access during draft to break Overwolf apps; Overplus bans; 2018 statement "we do not support or condone the use of any third-party modifications during matchmade games" — all from news search results, not a Valve policy page). Producer should therefore: read GSI only, never read memory, never inject or send keys to the game, never look up opponents during draft.
**Use as:** (b). Setup cost for the owner: copy one file (or let Producer write it — an owner decision since it is outside the Producer folder), add one Steam launch option, restart Dota.

### 5. xzion/dota2-gsi — https://github.com/xzion/dota2-gsi — 127 stars / MIT / Node.js / 30 commits, date n/s
Small event-emitter server; the origin of the `map:clock_time`, `hero:level`, `abilities:ability0:can_cast` naming Dotabod uses. Emits `newdata` with raw JSON; supports a list of accepted tokens; README warns that player-mode keys differ from spectator-mode keys and that some keys are not announced as "added", so wait for the first `map` event before reading state. **Use as:** (b) — 100-line pattern, MIT, safe to port to Python.

### 6. Aurora (antonpup/Aurora 1.8k stars, MIT, C#; maintained fork Aurora-RGB/Aurora 386 stars, MIT, 4,633 commits)
**What it is.** RGB-lighting app that unifies ~50 games into one state model. Verified from source tree: `Profiles/` has one folder per game (CSGO, Dota 2, LeagueOfLegends, Minecraft, RocketLeague, Osu, Overwatch, GTA5, Witcher3, EliteDangerous, Factorio, Stardew Valley, …) plus `Generic_Application`, `Desktop`, and shared base files `Application.cs`, `GameState.cs`, `Node.cs`, `AutoJsonNode.cs`, `GameStateParameterLookup.cs`, `MemoryReadingLightEvent.cs`, `GameState_Wrapper.cs`. `NetworkListener.cs` runs one localhost HTTP listener for all JSON-posting games **and** a named pipe (`Aurora\server`) for wrapper DLLs; both paths set the same `CurrentGameState` and raise one `NewGameState` event, so consumers do not care where data came from.
**Lesson (open question 3).** One listener, many sources, one "new state" event; each game = an *Application* with (a) how it is detected (process name), (b) a typed state tree, (c) user-visible rules that pick variables from that tree by path (`GameStateParameterLookup` = reflection so the UI can list "Player/Health" etc.). **Use as:** (b). **Caveat:** several of its integrations are memory readers — do not copy that part (see pitfalls).

### 7. Artemis — https://github.com/Artemis-RGB/Artemis (1.2k stars, non-commercial licence, C#) + Artemis.Plugins (38 stars)
Same idea, cleaner split: every data source is a *Module* plugin that publishes into a shared "data model"; `src/Modules` contains `Processes`, `Time`, `Performance`, `SystemEvents`, `Profiles`, `TestData`. Profiles activate from the Processes module (which exe is running). Docs pages 404'd, so data-model events and activation requirements are from the project description, **partly unverified**. **Lesson:** ship a `TestData` source from day one, and make "which game is running" just another module. **Use as:** (d). **Caveat:** licence is non-commercial — ideas only.

### 8. Lexogrine HUD Manager — https://github.com/lexogrine/hud-manager — 283 stars / licence n/s / Windows only; plus lexogrine/csgogsi (TypeScript)
The most mature GSI overlay ecosystem (CS2, Dota 2, LoL, Valorant, Rocket League, Apex). Patterns that transfer: (1) `GSI.digest(rawJson)` turns raw state into friendly objects **and** semantic events (`roundEnd`, `matchEnd`, `kill`, `mvp`, `bombPlant`, `timeoutStart`…) — raw-to-semantic in one library, UI never touches raw JSON; (2) a HUD is a folder with `hud.json` (metadata), `panel.json` (operator inputs), `keybinds.json`, `thumb.png`; (3) the same HUD is served either as an OBS browser source or a transparent window; (4) **"Run Test Data"** replays a recorded match into HUDs; (5) REST `/api/gsi` reports whether the game's cfg is installed. Related: drweissbrot/cs-hud (361 stars, ISC) — serves `http://localhost:31982/hud?transparent`, theming by CSS variables from a `/config` page.
**Lesson.** Producer's Opus-designed widgets "wired to live data" (section 3) should bind to digested fields/events, and a recorded-match replay button lets the owner test Dota widgets without playing. **Use as:** (b).

### 9. Toufool/AutoSplit — https://github.com/Toufool/AutoSplit — 331 stars / GPL-3.0 / Python
**What it is.** Image-comparison auto-splitter for speedruns — the best-documented "detect a screen without an API" tool. From `docs/tutorial.md`: capture methods (Windows Graphics Capture ≈60 fps and most compatible; BitBlt fastest but fails on hardware-accelerated/exclusive-fullscreen; Desktop Duplication; OBS Virtual Cam as a capture device); comparison methods (L2 norm — fast default; histogram — robust when things overlap; pHash — never with masks); masks = transparent pixels in the reference PNG; per-image settings in the filename: threshold `(0.9)`, pause after match `[10]` s, delay `#3500#` ms, loop `@3@`, flags `{d}` dummy step, `{b}` fire when similarity drops *below* threshold, `{p}`; an ordered sequence of images (state machine) plus a reset image.
**Lesson (open question 4).** For "moment spotting" and victory/defeat screens in games with no API: a folder of masked reference images per game, each with threshold + cooldown, evaluated in order, fed from OBS's own screenshot of the game source (keeps the "Producer only looks at OBS output" rule). Costs nothing and can gate the paid Claude watcher. **Use as:** (b). **Caveat:** GPL — re-implement (`cv2.matchTemplate`/L2 on a cropped region is ~20 lines).

### 10. Advanced Scene Switcher — https://github.com/WarmUpTill/SceneSwitcher — 1.6k stars / GPL-2.0 / C++ OBS plugin
OBS automation plugin with a Video condition (wiki verified): exact match, has/has-not changed, **pattern match** with threshold slider and alpha-channel mask, **OCR** (bundled Tesseract English model, text-colour selector), Haar-cascade object detection, check-area rectangle, reduced check frequency; plus process/window/audio conditions and a scripting API.
**Lesson.** Confirms the recipe (crop → mask → threshold → low frequency). Also a zero-code option. **Use as:** (c) a tool the owner could run alongside for one-off triggers, or (d). **Caveat:** two automations fighting over scenes; GPL.

### 11. deathcounter_ocr — https://github.com/Jan-9C/deathcounter_ocr — 27 stars / GPL-3.0 / Python
Counts "YOU DIED" screens: screenshot every 0.3 s → crop to `crop.json` → colour mask around the text colour → two half-blanked variants → Tesseract → **Levenshtein distance** to the target string under a threshold → +1, then a longer `refresh_time_success` delay as debounce. Ships helper scripts to make the crop and mask for a new game. **Lesson:** exact recipe for an automatic death counter in any game with a fixed death banner; fuzzy-match OCR output, never string-equal. **Use as:** (b).

### 12. ScoreSight — https://github.com/occ-ai/scoresight — 168 stars / MIT / Python 3.13 (PySide6, OpenCV, onnxruntime) / active (650 commits, PP-OCRv6 added)
Scoreboard OCR app: user draws boxes; PaddleOCR PP-OCR models via ONNX Runtime on CPU or Tesseract; per-box output averaging/stabilisation; outputs to text files, HTTP server, OBS WebSocket v5, browser overlays. **Lesson:** "draw a box on the stream picture, name it, read it as a number" is a game-agnostic way to wire any on-screen number to a widget; smoothing readings is mandatory. **Use as:** (b) or (c). MIT. Engines to consider: RapidOCR (9.0k stars, Apache-2.0, `pip install rapidocr onnxruntime`, CPU) and winocr (26 stars, MIT; Windows' built-in OCR, README benchmark ≈48 ms/image on one core, needs the Windows language OCR capability installed).

### 13. Twitch Predictions API (docs, verified) + leigholiver/foresee (1 star, SC2 only)
`POST/PATCH helix/predictions`, scope `channel:manage:predictions`; title ≤45 chars; 2–10 outcomes, each ≤25 chars; window 1–1800 s; **one prediction at a time**; end with `LOCKED`, `RESOLVED` (+winning outcome) or `CANCELED` (refund). Channel Points must be enabled (Affiliate/Partner). Dotabod is the only substantial open implementation tied to game results. **Lesson:** squad bets "settled when a game ends" (section 4) and chat predictions use the same match-start/match-end events. **Caveat:** Twitch only (nothing equivalent via Restream/Kick found); needs the Twitch app the owner must approve.

---

## B. Also worth knowing

**Dota**
- MrBean355/dota2-gsi — https://github.com/MrBean355/dota2-gsi — 28 stars, Apache-2.0, Kotlin. Separate typed classes for playing vs spectating; best plain-English cfg guide (wiki).
- MrBean355/admiralbulldog-sounds — 32 stars, Apache-2.0. GSI → sound triggers (before bounty runes, on heal) and a Discord bot that plays them in voice. Idea: GSI-triggered *visual* reactions (Producer must stay silent).
- Daniel-EST/dota2gsipy — 11 stars, LGPL-3.0, PyPI `dota2gsipy`, no dependencies, exposes `raw/previously/added`. Page says it needs "Python 3.15 or newer" → not usable on Producer's 3.12; write our own FastAPI route instead.
- adrian-miasik/stream-deck-plugins-dota-2 — 5 stars, C#. Roshan timer with dead/maybe/alive states; source of the launch-option date.
- Kiyogitpy/Dota2Gsi — 2 stars, MIT, Python. Roshan overlay coloured by thirds, stack/rune audio cues, hotkeys.
- z331225718/dota-helper — 0 stars, MIT. Good "what we deliberately do not do" list (no memory, no OCR of lineups, no key simulation, whitelist of stored fields, removes only its own cfg by marker).
- pjmagee/dota2-helper — 11 stars, GPL-3.0, archived. Stack/rune objective timers from GSI clock.
- Dan-Shields/dota-cams — 11 stars. GSI (spectator) + obs-websocket to show the selected player's camera — GSI→OBS source visibility precedent.
- odota/core (OpenDota) — https://github.com/odota/core — 1.6k stars, MIT. Free public API for post-match facts (result, hero, K/D/A, party) — the simple fallback when a match ended without a `win_team`. Rate limits not verified (docs page did not render).
- Overwolf Dota 2 event list (docs, proprietary) — a ready normalised vocabulary: `new_game`, `game_over`, `match_state_changed`, `match_ended{winner}`, `kill`, `death`, `assist`, `cs`, `gold`, `hero_leveled_up`, `hero_buyback_info_changed`, `hero_boughtback`, `hero_item_used`…; confirms state names `WAIT_FOR_PLAYERS_TO_LOAD, HERO_SELECTION, STRATEGY_TIME, PRE_GAME, GAME_IN_PROGRESS, POST_GAME, TEAM_SHOWCASE`.

**Counter-Strike**
- antonpup/CounterStrike2GSI — 187 stars, GPL-3.0, C#. Same cfg format (plus `round`, `bomb`, `allplayers`); same player-vs-spectator limit.
- Erlendeikeland/csgo-gsi-python — 62 stars, MIT. Minimal Python GSI server with token (`GSIServer((host,port), token)`).
- Nescabir/go-cs2-gsi (5 stars, Go), Morabotti/csgo-gsi-types (22, TS types).

**Other games (how each exposes state)**
- League of Legends — official Live Client Data API, `https://127.0.0.1:2999/liveclientdata/…` (`allgamedata`, `activeplayer`, `playerlist`, `eventdata`, `gamestats`), self-signed cert, poll it. Riot policy (verified): nothing that reveals info the client hides; the LCU (client/lobby) API is "not officially supported". RCVolus/league-prod-toolkit (165 stars, MIT) — browser-source overlays; README notes features lost to Vanguard. Its-Haze/league-rpc (63, MIT, Go) — reads LCU for phase.
- Valorant — techchrism/valorant-api-docs (595 stars, MIT) documents the unofficial local API; zayKenyon/VALORANT-rank-yoinker (577, ISC, final release) uses it, respects streamer mode, "at your own risk".
- Rocket League — SOS plugin (gitlab.com/bakkesplugins/sos/sos-plugin, GPL-3.0, websocket `ws://localhost:49122`, events like `game:update_state`); an official Rocket League Stats API now exists (page blocked, **unverified**; search results say enabled by an ini file, with community relays to the SOS format). ubelhj/OBSCounter (13 stars) writes per-game/per-session stats to text files; counts only finished games.
- osu! — tosuapp/tosu (617 stars, LGPL-3.0): memory reader serving `ws://localhost:24050/websocket/v2`, an overlay library with one-click installs and per-overlay settings. Good "local data server + overlay gallery" model; memory reading is fine there only because the game tolerates it.
- Speedrunning — LiveSplit/LiveSplit (1.9k stars, MIT): built-in server (named pipe `\\.\pipe\LiveSplit` always on; TCP/WebSocket port 16834 started manually) with `getcurrenttime`, `getsplitindex`, `getdelta`… A timer widget can read it.
- Sim racing — kutu/pyirsdk (400 stars, MIT, Python): `irsdk.IRSDK().startup(); ir['Speed']`. tariknz/irdashies (295, MIT, Electron): each widget at `http://localhost:3000/widget/<id>` as its own browser source; mock data for development.
- Log tailing — klayveR/poe-log-monitor (28, MIT): tails PoE `Client.txt` every 1000 ms → `area`, `death`, `level`, `whisper`, `afk`…; HearthSim/python-hslog (87, MIT): Hearthstone `Power.log` parser. Log tailing is the safest method where a log exists.
- Chess — Lichess API (docs repo 613 stars; open NDJSON streaming); Chess.com PubAPI is read-only, cached, no live moves; Bot-Rakshit/Titletuesday-widget polls it every 30 s (unverified beyond search summary).
- "What game is running" — JustTemmie/steam-presence (483, MIT, Python): Steam Web API for current game + rich-presence text (polls ~1/min, account must be online) and a local process-name list for non-Steam games. qwertyquerty/pypresence (748, MIT) only *sets* Discord presence; it cannot read it.
- Vision/other — pidgy/UniteHUD (23, Apache-2.0, Go): screen matching for a game with no API, serves JSON on `127.0.0.1:17069` (`/http`, `/ws`), self-reported ≈99% win/lose and ≈90% score accuracy. overtrack-gg/overtrack-cv (10, AGPL file present): per-frame processor pipeline with "short-circuit" processors that only run in certain states, and a `samples/` folder of screenshots per processor for tests. corp14x3/EZClips (0 stars, Apache-2.0): CS2 kill-feed detection — ROI 83–100 % width × 7–25 % height, Canny 150/250, match threshold 0.55 (README: <0.50 false positives, >0.70 misses), ≥150 red pixels to confirm it is *your* kill, 2 s cooldown, merge kills within 7 s. isaac-jordan/obs-screen-recognition (32, MIT): feature matching with masks → obs-websocket scene switch; suggests ~150 ms render delay so the switch lands before the frame. CGodiksen/highlightly (1, MIT): OpenCV kill-feed reading on Valorant/LoL VODs. royshil/obs-ocr (89, GPL-2.0, stalled) and royshil/obs-detect (179, GPL-2.0, archived Dec 2024).

---

## C. Looked at and rejected

- 9kmmrbot — github.com/9kmmrbot/9kmmrbot returned 404; could not verify.
- lexogrine/dotagsi — 404; could not verify.
- Steam `GetRealtimeStats` for own matches — needs a `server_steam_id` that Dotabod only gets through a bot Steam account logged into the game coordinator; too heavy and fragile for one PC.
- STRATZ API — could not verify terms/limits; Dotabod only uses it for top-100 Immortal win probability.
- floh22/LeagueBroadcast (222 stars, MIT) — memory reading; README: "no longer functions due to the introduction of Vanguard".
- HoneyHazard/PixelMatchSwitcher (83 stars) — needs a patched OBS fork.
- antonpup/Aurora as a dependency — it is a C# desktop app; ideas only. Artemis — non-commercial licence.
- mrjosh/dota2-obs-overlays (2 stars, 2 commits) — empty shell. noumanshoaib/dota-gsi, Kiyogitpy/Dota2Overlay — trivial.
- Overwolf / Dota Plus / Outplayed / Medal / Insights — closed source; Overwolf's event names are useful, the platform is not.
- Apex / Fortnite / Overwatch 2 — no local official API found; only small OCR hobby projects (Rosswell/apex-ocr, archived OWIG). Use the generic vision path.
- Minecraft mods (DeathClip, Killclipper, StreamBridge, Tally) — found on mod sites, source/licence not confirmed.
- Poker HUDs (fpdb-3, easyPokerHUD, Furax) — hand-history trackers, no stream-overlay or hole-card-delay feature found.
- Audio-cue detection — no working open-source repo found; only the technique (normalised cross-correlation against a recorded clip, threshold + refractory period). Unproven; also Producer does not capture game audio today.
- Maulana098/Rocket-League-Bakkesmod — looks like a malware-bait repo; avoid.

---

## D. Cross-cutting findings

### Agreed best practice
1. **Push → diff → named events.** Every GSI tool keeps the last state, diffs, and emits semantic events; UI never reads raw JSON (Dotabod, xzion, csgogsi, Dota2GSI, Overwolf).
2. **Gate everything on "is this a real match of mine"** (playing, not spectating, not arcade/demo) and, for public output, "am I live".
3. **Match id as idempotency key**; store "handled" markers so reconnects and restarts do not double-count.
4. **Pause and reconnect awareness** for timers (use game time, not wall clock).
5. **De-duplicate** the `events[]` array and debounce vision hits (cooldown after a match).
6. **Stale detection**: if heartbeats stop, clear game widgets.
7. **Replayable fixtures**: recorded payloads/screenshots to test without the game (LHM "Run Test Data", overtrack `samples/`, irdashies mock SDK, Artemis TestData, Dotabod `__tests__`).
8. **Overlays as local browser sources fed by a local websocket** — what Producer already does.

### Pitfalls
- Memory reading breaks on patches and trips anti-cheat (LeagueBroadcast/Vanguard). Use only official feeds, logs, or pixels.
- `win_team` never arrives if the player leaves early; `win_team: 'none'` also appears on reconnect. Need a fallback and a "not scored" path.
- Player-mode payload differs from spectator-mode; libraries written for casters assume data a player never gets.
- OCR on raw frames is unreliable; crop, colour-mask, fuzzy-match, smooth.
- Never log raw GSI bodies (they contain the token).
- Forgetting the launch option is the #1 setup failure — detect "dota2.exe running but no packets" and show the fix in the panel.
- Opening predictions/announcements without stream delay spoils results.

### Answers to the open questions

**(1) What does GSI give a playing user, and how are things derived? Policy?**
A player gets only their own data: `provider`, `map` (matchid, game_state, clock_time, game_time, paused, win_team, team scores, daytime, customgamename), `player` (activity, team_name, K/D/A, last hits/denies, kill_streak, kill_list, gold, GPM/XPM, net worth…), `hero` (id, name, level, alive, respawn_seconds, buyback_cost, buyback_cooldown, hp/mana, status flags, smoked), `abilities`, `items` (with cooldowns/charges), `events[]` (roshan_killed, aegis_picked_up/denied, bounty rune, tips, chat events), plus `previously`/`added`. Not available while playing: other players' heroes/items/K-D-A, draft, buildings, couriers, minimap, live Roshan health. Lobby type (ranked/unranked) and game mode are also not in the payload (Dotabod fetches them separately), so "Turbo" must be asked or inferred.
- Match start: non-zero `map.matchid` + `player.activity=='playing'` + hero name set + `win_team=='none'`.
- Phase: `map.game_state` → picking (`HERO_SELECTION`), strategy (`STRATEGY_TIME`), loading (`WAIT_FOR_PLAYERS_TO_LOAD`), playing (`PRE_GAME`, `GAME_IN_PROGRESS`), post-game (`POST_GAME`), menu (`INIT`/no map). Queueing is **not** visible in GSI (Dotabod's queue blocker is a static cover) — use vision or the owner's habit for "queueing".
- End + result: `map.win_team` vs `player.team_name`; fallback on POST_GAME/INIT; last resort ask the owner or check OpenDota later.
- K/D/A: `player.kills/deaths/assists` (diff for "death just happened" reactions).
- Roshan/Aegis: from `events[]`; 8–11 min window, Aegis 5 min, halve Roshan for Turbo, freeze on `map.paused`. Whether `map.roshan_state` is populated for players is *unverified* — Dotabod uses the events instead.
- Buyback: `hero.buyback_cost`, `hero.buyback_cooldown`, `player.gold`.
- Policy: official feature, requires `-gamestateintegration` since March 2022, may cost some FPS; no ban risk found for read-only own-data use. Keep away from opponent lookups and memory.

**(2) Automatic behaviours Dotabod has that Producer has not planned:** minimap blocker; phased picks blocker; queue blocker; "game disconnected" scene; auto Twitch predictions with refund on unscored games; MMR/rank badge with ±change per ranked game (solo vs party); Aegis timer and Aegis-denied/snatched callouts; neutral-item tier timers; late-Midas, unused-TP, Treads-toggle, smoke, pause, first-blood-death, "died with unused Wand", bounty-rune and tip announcers; kill-streak callouts; notable players; win probability; auto-run chat commands at match start; chat commands (!wl, !mmr, !gpm, !items…); per-feature on/off switches; stream-delay offset; unresolved-match reminders; stale-GSI overlay clearing; setup verification (`!ping`); spectator/arcade suppression. For Producer most of these fit as private tips or silent overlay reactions (no chat output is planned), all as autonomy-level behaviours.

**(3) Game-agnostic events layer.** Recommended shape (my synthesis of Aurora, Artemis, LHM, Overwolf's vocabulary):
- `GameAdapter` per game with: `detect()` (process name / window), `source` type — *push* (Valve GSI HTTP), *poll* (LoL :2999), *socket* (Rocket League, tosu, LiveSplit), *log tail* (PoE, Hearthstone), *shared memory SDK* (iRacing), *vision* (reference images/OCR boxes on OBS screenshots), *manual* (voice/panel) — and a `digest()` that outputs two things:
  - a **state tree** (plain dict with dotted paths, e.g. `dota.player.kills`) that widgets and rules can bind to, with a schema so the panel can list fields;
  - **normalised events**: `{game, type, ts, match_id, data, confidence, source}` where `type` comes from a small shared list: `game_detected/closed`, `phase_changed` (menu, queue, draft, loading, playing, paused, post_game), `match_started`, `match_ended{result: win|loss|unknown}`, `kill`, `death`, `assist`, `objective{name}`, `timer_started{name, min_s, max_s}`, `stat_changed{path}`.
- One internal bus; win/loss record, K/D/A widgets, tilt meter, scene rules, moment spotting, predictions and the recap subscribe to normalised events only — so adding a game is one adapter file plus fixtures.
- Every adapter ships recorded fixtures and a "replay test data" button.
- All adapter output is data, never commands (matches Producer's rule that game data can only update trackers/displays/layouts/memory).

**(4) Cheap local detection that works without an API.**
- Masked template match on a cropped region of the OBS screenshot (AutoSplit, ASS, EZClips): thresholds ~0.55 for edge-matched small icons, ~0.9 for full-screen banners; cooldown after each hit; confirm with a colour-pixel count.
- OCR of a fixed banner with colour mask + Levenshtein (deathcounter_ocr), polling ~3 Hz, debounce.
- OCR of user-drawn number boxes with smoothing (ScoreSight) using RapidOCR/PP-OCR on CPU or Windows OCR.
- Feature matching with masks for resolution tolerance (obs-screen-recognition).
- State-gated pipelines (overtrack-cv) so expensive checks only run in the right phase.
- Log tailing where a log exists. Audio cues: technique only, no proven project.
All CPU-only, so fine with the AMD card. Reported accuracies are self-reported (UniteHUD ≈99 % win/lose).

**(5) Stream-safety features to consider.** (a) Minimap cover while `playing` (needs minimap size/side setting; semi-transparent like Dotabod so viewers still see heroes but not wards); (b) picks cover during `HERO_SELECTION` with Dotabod's phased reveal; (c) queue cover hiding "Finding match" + timer (GSI cannot see queue, so trigger by vision or manual/voice); (d) automatic scene on game disconnect/stale GSI; (e) one stream-delay setting respected by anything sent to chat; (f) never show opponent lookups; (g) respect games' streamer modes. Producer's advantage: blockers render in the local overlay from local GSI, so they appear with no cloud round-trip. These overlap with the planned privacy guard and should use the same cover mechanism.

### Feature ideas not yet planned
- Automatic buyback status widget (ready / cooldown / short by N gold) — no voice needed.
- Automatic Roshan + Aegis timers from GSI events (voice becomes the backup, e.g. when the enemy kills Roshan out of vision — GSI still reports the event; *whether it fires without vision is unverified*).
- Death/kill-streak **reactions** on widgets straight from GSI (ties into "Reactions" in section 3).
- Tilt meter inputs beyond deaths/losses: deaths in the first 10 minutes, death streak without a kill, time spent dead (`respawn_seconds`), GPM drop, pause count.
- Session card: per-game hero, result, K/D/A, duration — feeds the recap for free.
- "GSI not connected" panel diagnosis (Dota running, no packets → show launch-option fix).
- Replay-test-data button for Dota widgets.
- Draw-a-box OCR binding for any game number; reference-image "moment" triggers that fire the replay buffer.
- Squad bets and Twitch predictions settled from `match_ended`.
- Game detection by process to auto-pick the layout per game (section 2) before any game data arrives.
