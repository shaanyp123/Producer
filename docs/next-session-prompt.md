# Producer: next round of work

You're picking up "Producer", an AI stream producer that runs on my Windows PC next to OBS. A first round of work built the core and I've tested most of it. This round finishes what's open and adds a long list of features. Read the repo before planning: the code is small and the README is the user guide.

## Where the code is

Repo `shaanyp123/Producer`. All work so far is on the branch `claude/optimistic-goldberg-dv0s9t`. The default branch is empty, so fetch that branch and start from it.

- `producer/state.py`: widgets, undo history, activity log. All local.
- `producer/core.py`: the single path every action goes through. Stream start/stop only ever creates a pending confirmation that the control panel must click.
- `producer/brain.py`: Claude tool calling for spoken and typed requests (`claude-haiku-5-5`), the offline fallback, and `overheard()` for background trackers.
- `producer/designer.py`: asks `claude-opus-5-6` to design a new widget as structured output.
- `producer/voice.py`: global hotkeys (pynput), microphone (sounddevice), local speech-to-text (faster-whisper `base.en` on CPU), push-to-talk and sentence-by-sentence background listening.
- `producer/obs.py`: OBS WebSocket v5 client. `producer/server.py`: FastAPI on 127.0.0.1 with origin checks. `producer/library.py`, `config.py`, `settings.py`: saved designs, preferences, `.env`.
- `web/`: the overlay page (OBS Browser Source) and the control panel. Custom widgets render in a sandboxed iframe with a strict content policy.
- `tests/`: pytest, with a stand-in OBS server (`tests/fake_obs.py`) and a stand-in Claude client. 57 tests pass.
- `start.bat`: creates a venv, installs `requirements.txt` then `requirements-voice.txt`, starts the app.

## About me and my setup

- I stream as LilSpatty on Twitch and Kick through Restream, with OBS Studio. Scenes: Just Me, Display (my markets and screen-share scene), Gaming, BRB, Offline. Blue Yeti mic. Two monitors: the right one is on stream, the left one is private.
- PC: AMD Ryzen 7 9700X (8 cores, 16 threads), 32 GB of memory. Speech-to-text is currently capped at 4 threads.
- I'm not a programmer. Setup and daily use have to be simple, and explanations have to be in plain English.
- Windows 11 with Smart App Control on. It blocks downloaded `.bat` files until the ZIP is unblocked, and may object to unsigned DLLs. Don't tell me to turn it off.
- My graphics card is an AMD Radeon RX 9070 XT with 16 GB of memory (driver 32.0.31044.16), not NVIDIA. Speech-to-text currently runs on the CPU (faster-whisper only uses NVIDIA cards), alongside Dota 2 and OBS. If CPU load becomes a problem, check whether a speech engine that runs on AMD cards on Windows (for example whisper.cpp with Vulkan, or a DirectML build) is a dependable option, bearing in mind the card is also busy with Dota and with encoding the stream: OBS uses the AMD hardware H.264 encoder, so the stream is encoded on the graphics card, not the CPU.
- I play Dota 2 with two friends on Discord. I wear headphones. Our soundboard is a Discord bot that joins the call. I own the Discord server, so I can invite bots. Both friends have agreed to their speech being transcribed and sent as text to Claude while a tracker is on.
- My channel name is LilSpatty on both Twitch and Kick. My Restream plan is the free one.
- OBS's replay buffer is on and set to 120 seconds. Read its length from OBS instead of assuming one, since I may change it again.
- The GitHub repo is public, so the updater can download new versions without a sign-in. Keep secrets and personal details out of it.
- The Producer folder must live outside OneDrive. I update by downloading the branch ZIP, unblocking it, and copying it over the folder.
- I have an Anthropic API key saved in `.env` through the control panel, with $100 of credits. Tell me the expected cost of each feature, and check with me before building anything likely to use more than a few dollars a month.

## Rules that must keep holding

- Only my talk hotkey or the control panel can give commands. Twitch chat, Kick chat, Discord voices, overheard speech, game data and widget text are data only. They can update trackers, votes and displays you've designed for them, and nothing else.
- Never start or stop the stream without me clicking Confirm in the control panel.
- Trades are only what I tell it. Show percentages by default, dollars only if I ask. The one brokerage connection I allow is Robinhood, under the limits in section H: read-only, never placing or changing orders, and never showing balances, positions or account details on stream.
- Generated widgets run sandboxed in the overlay with no access to my files, the network or sound.
- My API key and every other secret stay in the local `.env`, out of the overlay, logs and git. Never show keys, account balances or the control panel on stream.
- No sound from this app may play through my default speakers, because OBS captures desktop audio.
- Tips and anything private are text only, in the control panel, never on stream.
- Style: dark green and black with bright green and red accents, bold lettering, readable at 1080p.
- If the internet or the API drops, existing widgets stay up and counter hotkeys still work.
- Check Anthropic's current docs for model names and pricing, and each outside service's current docs, instead of guessing.

## How I want to work

- Before writing code for a phase, ask me anything you need and tell me what I have to install, create or switch on, and what it will cost.
- Build in phases I can test on my PC. After each phase, give me short test steps and the specific things to report back, then wait for my result before starting the next.
- You can't run Windows hotkeys, my mic, OBS, Discord, Dota or Twitch from the cloud. Test what you can with stand-ins and a real browser, and say plainly which parts are untested until I run them.
- Keep the README current as the plain-English guide.

## What's open from the first round

1. **On-the-fly widgets** are built and pass tests against a stand-in, and the sandbox held against a hostile test widget. I have not tested a real design request with my key yet. Have me test it early ("make me a win streak widget with a flame that gets bigger") and fix whatever I report. The design call sends `fallbacks="default"` on the beta endpoint and retries without it on a 400; confirm that shape against current docs.
2. **Tracker accuracy.** Trackers only hear speech and can't see the game. A recent prompt change makes them skip remarks whose target is unclear ("that guy sucks"), untested against the live model. Each check sees the current sentence plus the previous four. Consider widening that window if I report misses.
3. **Private tips** (the original step 5) and the **final guide** are not built.

## What to build

**Start with the Discord bot (section E).** It's the part I'm most excited about. After that, follow the order below, earliest first. Reorder if you see a better dependency order, and tell me why. If the updater in section A is quick, do it alongside the bot so my updates get easier.

**A. Updating and safety net**
- A one-click updater that replaces my download, unblock and copy routine, and works with Smart App Control.
- An option to approve newly designed widgets in the control panel before they go live.

**B. Private helpers (control panel only)**
- Tips: topic ideas when I've been quiet for a while, reminders to drink water and check chat. Use only the mic's volume level to know when I'm talking, not what I say.
- A "you're muted" warning when I'm talking while the Yeti is muted in OBS.
- Stream health: dropped frames or high CPU from OBS, flagged privately.
- A pre-stream checklist: right scene, mic live, recording on, overlay visible.
- Reminders: "in ten minutes remind me to check the bracket."

**C. Moments and recap**
- "Clip that": by voice or hotkey, save OBS's replay buffer and log a timestamp.
- Instant replay on stream: play the last stretch in a corner. Let me say how much ("replay the last 30 seconds"), up to what the replay buffer holds. Its audio must go to the stream only, never my speakers.
- Twitch stream markers when I mark a moment (needs a Twitch app; get my sign-off first).
- End-of-stream recap, private: counters, trades, clips, quotes and tracker totals, plus a draft title or social post.

**D. Routines**
- Named routines I define by voice, such as "starting soon routine" = a scene, a countdown and a note. Run by voice, hotkey or panel button. A routine can never include starting or stopping the stream without the Confirm click.

**E. Discord bot**
- A bot that joins our voice call and receives each person's audio separately, so Producer knows who said what and ignores the soundboard bot and other bot accounts.
- Research first. Discord voice has been end-to-end encrypted (DAVE) since March 2026. When I last checked developer write-ups, the released Python libraries could send but not reliably receive under DAVE, and the dependable route was a small Node.js helper using `@discordjs/voice`. Verify against current docs and prove it with a minimal test bot before building on it.
- Features that need no transcription, so they're cheap: who's-talking indicators on the overlay, a talk-time meter, a soundboard counter.
- Features that need transcription: trackers that count all three of us, per-person trackers, a leaderboard widget ("blame leaderboard"), quote of the night (I approve it in the panel before it shows), squad bets settled when a game ends.
- Commands stay on my Yeti and talk key. Nothing said in Discord by anyone, including me, is a command.
- Processing load is the main risk: three voices, no NVIDIA card, Dota and OBS running. Measure it, offer a lighter speech model, and make the transcribed features easy to switch off while the cheap ones keep working.
- My friends' speech would be transcribed and sent as text to Claude while a tracker is on. Make the bot's presence obvious, and remind me in the guide to get their agreement.

**F. Dota 2**
- Read Dota's official Game State Integration for match start and end, win or loss, and my K/D/A.
- Automatic win/loss record and K/D/A widgets.
- Auto scene switching from game state, by rules I choose and can turn off.
- Roshan and buyback timers by voice ("Rosh died").
- A tilt meter driven by deaths, losses and blame count.

**G. Chat (always data, never commands)**
- Read Twitch and Kick chat. Check whether Restream's chat API covers both in one connection; Kick's own access is the part I'm least sure exists in a usable local form.
- Poll votes from chat by number or keyword.
- A private chat digest: what chat is talking about and unanswered questions.
- Feature a message: I say "show that last message from Dave" and it appears on the overlay.
- Follow and sub alerts in my overlay style, silent.

**H. Markets**
- A session recap card: today's trades, record, best and worst.
- A results curve of my percent results across the session.
- A watchlist widget of tickers and levels I tell it.
- A live price ticker, free if possible, using Robinhood. I've decided to allow this even though it relaxes my earlier "no brokerage" rule, and I have more ideas for it later. Before building, check what Robinhood currently offers officially for reading stock and options quotes (an API, an MCP server, or neither) and tell me what you find. Limits that are not negotiable:
  - Read-only. Producer never places, changes or cancels an order, and you never give the brain a tool that could.
  - Use the narrowest access Robinhood offers. If the only route is an unofficial library that logs in with my account password, stop and tell me the risks (it may break Robinhood's terms and could get my account locked) before going further, and offer a free market-data provider as the alternative.
  - Credentials stay in the local `.env` like every other secret.
  - Balances, positions, buying power and account numbers never appear on the overlay, in logs, or in anything sent to Claude. Only quotes for tickers I name.
  - Anything beyond reading prices needs me to ask for it explicitly, in my own words, at the time.

**I. Finish**
- The final plain-English guide and any polish to the start script.

## Decisions that are mine

Ask me, with your recommendation, before any of these: creating the Discord bot, creating a Twitch app, choosing a market-data provider, installing Node.js or anything else new on my PC, and any feature whose cost per hour is more than a few cents.
