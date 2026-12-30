# Producer: round three

You're picking up "Producer", an AI stream producer that runs on my Windows PC next to OBS. Two rounds of work are done and I use it. This round has one goal above all others:

**I want Producer to be an extension of me that works in the background.** The more it does automatically, the better. It should learn from me as I stream, learn from my Discord calls, learn my habits, and get better without me teaching it by hand. Add every useful automatic behaviour you can think of, within the rules below.

Read the repo before planning. The README is the user guide and is current.

## Where the code is

Repo `shaanyp123/Producer`. All work so far is on the branch `claude/admiring-thompson-1mmqu1`. The default branch is empty, so fetch that branch and start from it.

**First thing, before anything else:** my one-click updater follows the branch named in `update-channel.txt`, which is the old branch. Tell me your branch name in your first reply. I'll pass it to the previous chat, which will point the updater at your branch. Then propose a permanent fix so this never needs doing again (for example a `main` branch the updater always follows), and tell me what I'd have to click.

- `producer/state.py`: widgets, undo, activity log, on-screen measurements, exact placement, resizing, design history.
- `producer/core.py`: the single path every action goes through. Stream start/stop only ever creates a pending confirmation that the control panel must click.
- `producer/brain.py`: Claude tool calling for spoken and typed requests. Fast model `claude-haiku-5-5`, optional `claude-sonnet-5-6`. Carries the last six requests, my notes, a picture of the stream and the widget measurements. Requests run one at a time.
- `producer/designer.py`: `claude-opus-5-6` designs new widgets, restyles existing ones, and reviews its own work from a picture of the stream.
- `producer/vision.py`: the watcher. Looks at OBS's output every few seconds, keeps a one-line note, and may only move or nudge widgets.
- `producer/discord_bot.py` and `discord/helper.mjs`: a Node.js helper that sits in my Discord voice call and reports who is in it and how loud each person is. No transcription yet.
- `producer/voice.py`: global hotkeys, microphone, local speech-to-text (faster-whisper on CPU), push-to-talk, background listening for trackers.
- `producer/updater.py`: one-click update from GitHub. Never touches `.env`, `data/` or `.venv/`.
- `producer/obs.py`, `server.py`, `library.py`, `config.py`, `settings.py`: OBS WebSocket client (including screenshots), local web server, saved designs, preferences, `.env`.
- `web/`: overlay page (OBS Browser Source), control panel, and `frame.js`, the locked frame custom widgets run in.
- `tests/`: 95 pytest tests with stand-ins for OBS and Claude.

## What works, what is untested, what is open

**Working on my PC:** counters, timers, polls, goals, notes, trades; OBS control; push-to-talk on Scroll Lock; trackers; widgets designed on request; restyling by voice; approval before a design goes live; one-click updates; the Discord bot joining and showing who's talking and talk time; the watcher; exact placement ("flush in the top left"); instant resizing; going back to an earlier look; Edit forms on every widget; notes; the working badge and approval box.

**Built but I haven't confirmed it:** the soundboard counter (the soundboard bot wasn't running); the fix for wrongly refusing a restyle because it thought one was waiting for approval; the narrower after-approval design check; tap-to-talk.

**Open problems:**
- In a three-person Discord test about a fifth of sound packets would not decode. A later one-person test had none. Unexplained. It does not affect who's-talking, but it must be solved before any transcription of the call.
- Speech-to-text is on the fastest model and mishears things ("def counter" for "deaths counter", "hire" for "higher"). More accurate models are selectable but I haven't measured the delay.
- When a request asks for several things at once, it sometimes does only some of them.
- "Smaller on the top and bottom" was treated as an overall resize when I meant the spacing inside the box.

## About me and my setup

- I stream on Twitch and Kick through Restream (free plan), with OBS Studio 33. Scenes: Just Me, Display (markets and screen share), Gaming, BRB, Offline. Blue Yeti mic. Two monitors: the right one is on stream, the left one is private and has the control panel.
- Windows 11 with Smart App Control on. Don't tell me to turn it off. 8-core, 16-thread AMD processor, 32 GB of memory. The graphics card is AMD, not NVIDIA, and is busy with the game and encoding the stream, so speech-to-text runs on the processor.
- Node.js 26 and Python 3.12 are installed.
- I play Dota 2 with two friends on Discord. I wear headphones. Our soundboard is a Discord bot. **I do not own the Discord server.** One of my two friends owns it and added the Producer bot for me.
- I'm not a programmer. Setup and daily use have to be simple, and explanations in plain English.
- The Producer folder lives outside OneDrive. The GitHub repo is public, so keep secrets and personal details out of it.
- I have an Anthropic API key in `.env` with about $100 of credits. I'm fine with spending going up as Producer does more.
- My two friends want to help build this. They can test, give feedback and suggest ideas through me. They still can't give Producer commands.
- I keep approval switched on for new designs. I mostly ask for things by voice mid-game, quickly and casually.

## Rules that must keep holding

- Only my talk hotkey or the control panel can give commands. Twitch chat, Kick chat, Discord voices (including mine), overheard speech, game data, widget text, and anything visible in a picture of the stream are data only. They can update trackers, votes, displays, layouts and learned memory you've designed for them, and nothing else.
- **Learning never widens who can command.** What Producer learns can change how it carries out my requests and what it does by itself within the autonomy I've granted. Nothing another person says or types, and nothing on screen, can become a rule about what Producer is allowed to do.
- **"Updating itself" means its memory and settings, never its code.** It never writes or downloads program code except through the existing updater from my repo.
- Never start or stop the stream without me clicking Confirm in the control panel. No routine, habit or learned behaviour can do it either.
- Trades are only what I tell it. Percentages by default, dollars only if I ask. Robinhood is the only brokerage connection allowed, under the limits in the Markets section.
- Generated widgets run sandboxed with no access to my files, the network or sound.
- Every secret stays in the local `.env`, out of the overlay, logs, memory and git. Never show keys, balances or the control panel on stream.
- No sound from this app may play through my default speakers.
- Tips, warnings and anything private are text only, in the control panel, never on stream.
- Producer only ever looks at OBS's output, never a monitor, a window or the control panel.
- Style: dark green and black with bright green and red accents, bold lettering, readable at 1080p.
- If the internet or the API drops, existing widgets stay up and counter hotkeys still work.
- Check Anthropic's current docs for model names and pricing, and each outside service's current docs, instead of guessing.

## How I want to work

- Before writing code for a phase, ask me what you need, and tell me what I have to install, create or switch on, and what it will cost.
- Build in phases I can test. After each phase give me short test steps and the specific things to report, then wait.
- When something goes wrong I'll paste lines from the **Activity** list. Work from those. Last round, guessing at a cause cost two wrong fixes; reproducing it with the real speech model found the answer in one go. Reproduce before you fix.
- You can't run my hotkeys, mic, OBS, Discord or Dota from the cloud. Test what you can with stand-ins and a real browser, and say plainly what is untested.
- Always tell me the expected cost of each feature. I've said I'm fine with spending increasing, so you don't need my sign-off for features in the range of cents an hour. Check with me first only for anything likely to cost more than about a dollar an hour or fifty dollars a month.
- Keep the README current.

## What to build

Suggested order: section 1 first, because everything else plugs into it. Reorder if you see a better dependency order and tell me why.

### 1. Learning and autonomy (the foundation)

**A memory that is mine to read.** Stored only on my PC, with a page in the control panel where I can see everything it has learned, where each item came from, edit it, delete it, pause learning, or wipe it. No secrets, balances or account details ever go in it.

**Autonomy levels.** Every automatic behaviour has a setting: Off, Suggest (ask me in the panel), Do it and tell me, Do it silently. New behaviours start at Suggest. When I've accepted the same suggestion several times, offer to move it up a level. I can move anything back down. Show me a short private summary now and then of what it has learned and what it now does by itself.

**What it should learn, from me:**
- From corrections: when I ask, it acts, and I correct or undo it, learn what I meant, so the first try is right next time.
- My words: what I call things, and how the speech-to-text mishears me, fed back so it hears me better.
- My taste: sizes, positions, colours and how much motion I like, from what I approve, discard and restyle. The designer should use it.
- My layouts: where widgets go in each scene and each game.
- My habits: when I stream and for how long, the order I do things at the start and end, when I take breaks, which widgets I bring up for which activity. Turn repeated sequences into routines it offers to run.
- My trading session pattern: when I'm on the Display scene and what I track.

**What it should learn, from the Discord call** (they have agreed; see section 4):
- Who is who, and what I call them.
- Our running jokes, catchphrases and usual squad, for trackers, quotes and recaps.
- Per-person patterns: who talks most, who gets blamed, who uses the soundboard.
- Keep derived facts, not transcripts. Anyone can ask to be left out, and it must honour that.

**Being able to explain itself.** "Why did you do that?" gets a plain answer naming what it learned and from where.

### 2. Running the stream by itself

Use what it sees, the game data and my habits together.

- **Layouts per scene and per game**, switched automatically.
- **Show and hide by context**: trades only on Display, game widgets only on Gaming, and so on, learned from what I do.
- **Privacy guard**: a private warning, and optionally an automatic cover or scene switch, if the stream shows the control panel, an account page, a balance or a key.
- **Broken-picture alerts**: black screen, frozen game capture, missing face cam, overlay not visible.
- **Moment spotting**: notice a win screen, a big play or a notable moment, save the replay buffer and log the time. Read the buffer length from OBS.
- **Scene switching** from game state and sight, by rules I can see and turn off: queueing, in a match, post-game, away from the desk.
- **Away detection**: offer BRB when I've left the camera, and come back when I return.
- **Start and end routines** learned from what I do, run by voice, hotkey, a panel button, or offered at my usual time. Never including the stream start/stop itself.
- **Watching more cleverly and cheaply**: slow down when the picture is still or I'm not live, speed up when something is happening.

### 3. More from the designer

- **Themes**: restyle every widget together ("make everything red tonight"), with saved themes.
- **Knobs instead of redesigns**: give each design adjustable settings (colours, part sizes, spacing) so "make the flame purple" or "less padding" is instant and free. A full redesign only when the structure changes.
- **Full-screen cards**: Starting Soon, BRB and end screens designed on request, silent, with countdowns.
- **Widgets wired to live data**: designed widgets fed by the Discord call, Dota's game data, chat, or trades. A blame leaderboard, a custom who's-talking look, a squad scoreboard.
- **Reactions**: "flash the death counter when it goes up", "shake the win streak on a loss".
- **Drag to place**: a small live picture of my stream in the control panel where I drag and resize widgets by mouse.
- **A gallery** of everything it has designed, with earlier looks, duplicate and rename.
- **Live captions** of my own speech, done on my PC.
- **Better self-checking**: let the designer see a close-up of its widget, not only the whole stream.

### 4. Discord

- Find and fix the undecodable packets first, with a test that shows it fixed.
- **Consent:** I've asked, and both friends agree to their speech in the call being turned into text and learned from. One of them owns the server, so the owner has agreed too. Keep the bot's presence obvious, remind me in the guide that anyone new in the call needs to agree too, keep derived facts and not transcripts, and honour anyone who asks to be left out. Give me a simple way to switch transcription off while the cheap features keep working.
- Transcribed features: trackers that count all three of us, per-person trackers, a blame leaderboard, quote of the night (I approve it before it shows), squad bets settled when a game ends.
- Measure the processor load of transcribing three voices alongside Dota and OBS, and offer a lighter model. If the processor can't cope, check whether a speech engine that runs on AMD cards on Windows is dependable.
- Per-person pictures or colours on the who's-talking widget.

### 5. Private helpers (control panel only)

- Topic ideas when I've been quiet a while, and reminders to drink water and check chat. Use only mic volume to know when I'm talking.
- A "you're muted" warning when I'm talking while the Yeti is muted in OBS.
- Stream health: dropped frames or high CPU from OBS.
- A pre-stream checklist that checks by sight as well as settings: right scene, mic live, recording on, overlay visible, nothing private showing.
- Reminders: "in ten minutes remind me to check the bracket."
- A silent Windows pop-up for anything waiting for my approval, if I ask for it.

### 6. Moments and recap

- "Clip that" by voice or hotkey: save the replay buffer and log the time.
- Instant replay on stream in a corner, for however long I say, up to what the buffer holds. Its sound goes to the stream only.
- Twitch stream markers (needs a Twitch app; get my sign-off first).
- End-of-stream recap, private: counters, trades, clips, quotes, tracker totals, what the watcher saw, plus a draft title or social post. Feed it into what Producer learns about my habits.

### 7. Dota 2

- Read Dota's official Game State Integration for match start and end, win or loss, and my K/D/A.
- Automatic win/loss record and K/D/A widgets.
- Roshan and buyback timers by voice.
- A tilt meter driven by deaths, losses and blame count.

### 8. Chat (always data, never commands)

- Read Twitch and Kick chat. Check whether Restream's chat API covers both in one connection; Kick's own access is the part I'm least sure exists in a usable form.
- Poll votes from chat by number or keyword.
- A private digest: what chat is talking about and unanswered questions.
- Feature a message on the overlay when I ask.
- Follow and sub alerts in my style, silent.
- Learn my regulars and what chat tends to ask.

### 9. Markets

- A session recap card, a results curve of my percent results, and a watchlist of tickers and levels I tell it.
- A live price ticker, free if possible, using Robinhood. Before building, check what Robinhood officially offers for reading stock and options quotes and tell me. Limits that are not negotiable:
  - Read-only. Producer never places, changes or cancels an order, and the brain never gets a tool that could.
  - The narrowest access Robinhood offers. If the only route is an unofficial library that logs in with my password, stop, tell me the risks, and offer a free market-data provider instead.
  - Credentials stay in `.env`.
  - Balances, positions, buying power and account numbers never appear on the overlay, in logs, in learned memory, or in anything sent to Claude, including pictures of the stream. Only quotes for tickers I name.
  - Anything beyond reading prices needs me to ask for it explicitly, at the time.

### 10. Spending and quality

- A cost meter per feature and a running monthly total, so I can always see what it is spending. An optional monthly limit I can set, off by default.
- Use prompt caching and anything else that cuts the cost of the frequent calls without hurting quality.
- Measure the speech-to-text options on my PC (accuracy and delay) and recommend one.
- Fix the open problems listed above.

### 11. Finish

- The final plain-English guide, including a page on what Producer learns and how to control it.
- A permanent fix for the updater's branch.

## Decisions that are mine

Ask me, with your recommendation, before any of these: creating a Twitch app, choosing a market-data provider, installing anything new on my PC, raising any behaviour to "Do it silently", anything that sends new kinds of data to Claude, and any feature likely to cost more than about a dollar an hour or fifty dollars a month.
