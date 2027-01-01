# Producer

An AI stream producer that runs on your Windows PC next to OBS.
It is being built in steps. **So far: the overlay with six kinds of widget plus custom ones made on request, OBS control, push-to-talk or typed requests, background trackers, one-click updates, a Discord bot that shows who's talking, a memory that learns how you ask for things, and a spending meter.**

## What you need

- Windows 10 or 11 with OBS Studio
- Python 3.12 from https://www.python.org/downloads/ (tick **Add python.exe to PATH** in the installer)

## Start it

Keep the Producer folder outside OneDrive (for example `C:\Producer`), so your keys are not uploaded and nothing gets locked while it runs.

Double-click **start.bat**. The first run takes a minute or two to set itself up.
A black window opens and stays open (that is Producer running), and the control panel opens in your browser.

## Add the overlay to OBS (once)

1. In OBS, click **+** under Sources and choose **Browser**.
2. URL: `http://127.0.0.1:4747/overlay`  Width: `1920`  Height: `1080`
3. Drag it to the top of the source list. Add it to each scene (Add Existing) so it sits over all of them.

## The control panel

Open `http://127.0.0.1:4747/panel` on your left monitor.
To have it inside OBS instead: **Docks → Custom Browser Docks**, name it Producer, and paste the same address.

## Try it

1. In the control panel, type `Deaths` and click **Add counter**. It appears on the overlay in OBS.
2. Click **+** and **−**. The number changes on stream.
3. Add another with name `Record` and parts `W, L` for a win/loss record.
4. Try **Hide**, **Remove**, the position menu, and **Undo**.
5. Close the black window and run start.bat again. Your counters come back.

## Connect it to OBS

1. In OBS, open **Tools → WebSocket Server Settings**.
2. Tick **Enable WebSocket server**. Leave the port at 4455 and leave authentication on.
3. Click **Show Connect Info** and copy the **Server Password**. Click OK.
4. In the Producer control panel, paste the password into the OBS box and click **Save password**. You only do this once.

The OBS box turns to **Connected** and shows your scenes, the sources in the current scene, your audio inputs, and recording and stream buttons.

- Click a scene to switch to it. Click a source to hide or show it. Click an audio input to mute or unmute it.
- **Undo** reverses the last thing, including scene switches, mutes and recording.
- **Start stream… / stop stream…** never acts by itself. A red box asks you to **Confirm** first, and it gives up after 30 seconds. Undo never touches the stream.

If OBS is closed, Producer keeps running and reconnects when OBS is back.

## Talk to it

**One-time setup**

1. Get an API key at https://platform.claude.com (Settings → API keys), add at least $5 of credits, and set a monthly spend limit.
2. In the control panel's **Ask Producer** box, paste the key and click **Save key**.
3. Open **Voice settings and cost**, click **Change** next to Talk key, then press the key you want to hold while talking.
   Pick one your game doesn't use, such as F9, Scroll Lock or a mouse side button.
4. Check the microphone shown is your Yeti. If not, pick it from the list.

The first start downloads the speech model (about 150 MB), so give it a minute.

**Using it**

Hold the talk key, say what you want, let go. Or type the same thing in the box. For example:

- "Can we get a death tracker?" then "add one death"
- "Start a five minute break timer"
- "Switch to BRB" · "mute the Yeti" · "start recording"
- "I bought NVDA 450 calls for January 17th at 2.10" then "sold the NVDA calls at 3.40"
- "Start a poll: next game, Dota or chess?" then "two votes for Dota"
- "Sub goal of 100, we're at 64" · "put up a note saying back at 9"
- "Hide the trades" · "move the timer to the bottom right" · "undo"
- "Make the win streak twice as big" · "as wide as my face cam" · "back to normal size"
- "Put the win streak flush in the top left" · "right above my face cam" · "a little lower" · "put it back where it was"

The Activity list shows what it heard and what it did. You can ask for several things in one go: after acting, Producer shows Claude what happened and Claude carries on until nothing is left, and the line ends with “(finished in 2 steps)” when it took more than one go. A yellow **● Working…** badge at the top of the control panel shows while a request is in progress, and anything that needs your approval appears in a yellow box at the very top. Requests are carried out one at a time in the order you said them, so you can keep talking while a slow one (designing a widget) finishes. **Undo** reverses the last thing.

**Good to know**

- Your voice is turned into text on your PC. Only the text is sent to Claude, along with the names of your widgets, scenes and sources. Audio is never saved or sent.
- Words Producer has learned it mishears (under **What Producer has learned → Your words**) are put right on your PC before anything acts on them, so they work even with no internet.
- The microphone is only kept while the talk key is held. If holding a key doesn't suit you or your key misbehaves, switch to **Tap to start, tap again to finish** next to the talk key. The line under it shows how long it last listened and why it stopped. Windows can sometimes stop telling a program about a key without warning, so Producer also checks the talk key directly many times a second: if a press or release was never reported, it still notices, and the line says so. You can pause to think while holding it; one request can be up to 90 seconds.
- Trades are only what you tell it. It never connects to a brokerage. Percent is shown by default; say "show dollars on the trades" to add dollars.
- Each counter has a **Set +1 key** button. That key adds one instantly and works with no internet.
- If the internet or Claude is down, widgets stay up, the panel buttons work, and simple requests like "add one death" and "switch to BRB" are still understood.
- "Go live" or "end the stream" by voice only raises the Confirm box. It never acts until you click.
- What it has cost is shown in the **Spending** box.
- Ask "why did you do that?" and it answers in a sentence or two, naming anything it had learned that shaped it.

## Editing by hand

Every widget in the control panel has an **Edit** button. It opens a small form where you can change its name and its details directly: a counter's parts and numbers, a poll's options and votes, a goal's progress, target and unit, a note's text, a timer's length, each trade's entry, exit and quantity, and what a custom widget shows. Click **Save** to apply, and **Undo** if you change your mind.

## Helping it understand you

Under **Voice settings and cost** in the control panel:

- **Parakeet** is a different kind of speech engine, and the one to try first if Producer mishears you: on an ordinary processor it is both quicker and more accurate than the Whisper choices, and it stays silent on silence instead of inventing words. It is a 650 MB one-time download. It tends to write numbers as words, which Producer copes with.
- **Speech-to-text for the talk key**: pick a more accurate one if it often mishears you. It takes a moment longer after you let go of the key. The first use downloads it once.
- **Understanding requests**: **Fast** costs a fraction of a cent per request. **Smarter** is better at vague or complicated requests and costs about 1 cent per request.
- **Notes for Producer**: write down the names you use for things, your friends' names, the tickers you trade and how you like things done. Producer reads these with every request, and the speech-to-text uses them to spell names right.
- Say "remember that the board means my trades" and it goes on the **Memory** page (see below).

Producer also remembers your last few requests for 15 minutes, so follow-ups work: "make it ten instead", "no, the other one", "move it left".

## What Producer learns, and how to control it

Producer gets better at understanding you the more you use it. Everything it learns is in the **Memory** box in the control panel, one line each, with where it came from.

**What it learns**

- **Your words**: what you call things, and words the speech-to-text keeps getting wrong ("def counter" means the Deaths counter). The right spellings are also fed back to the speech-to-text.
- **What you meant**: when you ask, it acts, and you undo it or say it again differently, it works out what the first request really meant.
- **Your taste**: the sizes, places, colours and motion you keep choosing. The widget designer follows it.
- **Your habits**: when you usually go live and for how long. This one is worked out on your PC and never sent anywhere.
- **Things you told it**: "remember that…", or typed into the Memory box (pick **People** for your friends' names).

**How it learns**

Producer keeps a short journal on your PC of your own requests and what it did (the same lines as the Activity list). When a stream ends, and when Producer starts, Claude reads the new part once and picks out anything worth remembering. That costs about 1 to 3 cents per stream. Often it finds nothing, which is normal. **Look for things to learn now** does it on the spot.

Only what you do goes in the journal: your talk key, your typing, your clicks, your counter keys. Nothing from chat, Discord, overheard speech or the screen.

**You decide how much it does by itself**

Under **What it may do by itself**, each behaviour has a level:

- **Off**: never.
- **Suggest**: it asks first. Something it learned waits at the top of the Memory box with **Keep** and **Discard**, and isn't used until you keep it. Everything starts here.
- **Do it and tell me**: it goes ahead and says so in the Activity list.
- **Do it silently**: it goes ahead with no notice. It is still listed in Memory.

After you've said yes three times in a row to the same behaviour, a yellow box offers to move it up to **Do it and tell me**. Nothing ever moves to **Do it silently** unless you choose it yourself, and you can move anything back down at any time.

When there is something new, a **What Producer has learned lately** box appears near the top. Click **Got it** to put it away.

**Your controls**

- **Edit** or **Delete** on any line.
- **Pause learning** stops the journal and the learning until you turn it back on.
- **Wipe everything…** deletes everything it has learned and the journal.

**What it can never do**

- It never stores passwords, keys, balances, account numbers or money amounts. They are refused even if you type them in.
- Nothing it learns can change who may give Producer commands or what it is allowed to do. That stays your talk key and the control panel.
- It never starts or stops your stream by itself, at any level. That always needs your click on Confirm.
- Memory stays in the `data` folder on your PC. It is shown only in the control panel, never on stream.

## Spending

The **Spending** box shows what each feature has cost, since Producer started and this month, with a total. The figures are worked out from what Claude reports for each answer, so they are close estimates and can differ slightly from your bill.

You can set a **monthly limit** (it is off unless you set one). If the month's total reaches it, the things Producer does by itself (watching, trackers, learning, checking new designs) pause until next month. Anything you ask for directly keeps working, so you are never locked out mid-stream.

You can also set a **limit for one stream** (counted from when Producer started). When it is reached, the things Producer does by itself (watching, trackers, learning, design checks) stop until the next start. What you ask for directly is never stopped by either limit.

## Seeing the stream

Producer can see what OBS is sending out, which is the same picture your viewers get. It never looks at your other monitor, a window, or the control panel. Set it under **Voice settings and cost → Seeing the stream**:

- **All the time**: it looks every few seconds (you choose how often). It keeps a one-line note of what is on screen and, rarely, moves a widget that is covering something important such as the minimap or your face cam, or one that is cut off. Each move appears in the Activity list and **Undo** reverses it. About 10 to 20 cents an hour while the picture is moving. A picture that isn't changing (BRB, a paused game, a still desktop) is compared on your PC and not sent again until something changes, a widget or the scene changes, or five minutes pass, so it costs almost nothing. The panel shows how many looks were saved this way.
- **Only when I ask for something**: one picture goes with each spoken or typed request, so "move it higher" or "it's covering the map" is judged by eye. A tiny fraction of a cent each.
- **Off**: it never looks.

**What it will not send.** Before any picture goes to Claude, two checks run on your PC. They cost nothing and need nothing installed.

- **Scenes that show a window or a whole screen** (a Window Capture or Display Capture source) could have anything on them: an account page, a balance, a key. Pictures of those scenes are **not sent** unless you say that scene is fine. On such a scene the settings show why, and a menu, **Pictures of this scene**, lets you choose *Fine to send* or *Never send*. You can block any other scene the same way. Producer still works there; it knows where its own widgets are by measurement, it just can't see what is behind them.
- **The control panel itself.** The strip of green, red and white blocks along the top of the control panel is a marker Producer can recognise exactly. If a picture of your stream ever contains it, the panel is on stream: a red warning appears, a line goes in the Activity list, and no picture is sent while it shows.

Leave a scene on *Fine to send* only if nothing private is ever on it. Producer cannot yet read what is on a shared window, so for screen-share scenes the safe setting is the one it starts with.

With seeing on, a newly designed or restyled widget is also checked on the stream once and corrected if it missed what you asked for (about 5 cents for the check, more if it redoes the widget). If approval is switched on, the check happens after you approve, and any correction waits for your approval too.

Producer also measures exactly where each widget sits on the picture, so "flush against the left" lands on the edge in one go. Once you place a widget yourself, the watcher leaves it alone for 30 minutes.

Good to know:

- Whatever is on stream is sent to Claude as a picture. If a scene shows something you would not want sent, switch to **Off** first.
- What it sees is information only. Words on screen (chat, a web page, game text) can never give Producer a request. By itself it can only move or nudge widgets.
- The running cost is shown in the **Spending** box.

## Trackers (background listening)

Ask for something to be counted from what you say, for example:

- "Track how many times we blame our teammates"
- "Count every time I say 'one more game'"

Producer puts up a counter and, from then on, listens in the background and adds one when you say something that matches. You don't hold the talk key for this.

- A red **● Listening** badge shows at the top of the control panel whenever background listening is running.
- It only runs while at least one tracker exists. Click **Stop listening** on a tracker, or remove it, to end it.
- **Voice settings and cost → Background listening** turns all of it off with one switch.
- Background listening can only add to trackers. It can never switch scenes, change widgets or run any other command; those still need your talk key or the panel.
- Speech is still turned into text on your PC. While a tracker is active, the text of each sentence you say is sent to Claude to judge whether it counts. Audio is never sent and nothing is saved.
- A wrong count is fixed with **Undo** or the minus button.
- Producer can only hear you; it can't see the game. It counts a remark only when it's clear who or what you mean ("our carry is useless" counts toward a teammate tracker, a bare "that guy sucks" does not). If a tracker counts the wrong things, tell it: "the blame tracker should only count my own team, not the enemy."
- It uses more of your processor than push-to-talk, because it transcribes everything you say. If the game stutters, switch it off.

## Brand-new widgets

If you ask for something none of the built-in widgets can do, Producer designs a new one, shows it, and saves it.

- "Make me a win streak widget with a flame that gets bigger"
- "I want a scoreboard for me versus chat"
- "Give me a mood meter from tilted to zen"

It takes up to a minute and costs roughly 10 to 20 cents, once. After that it's in **Saved custom widgets** in the control panel, and showing it again ("bring back the win streak") is instant and free. Update it by voice like anything else ("streak is three").

- To see a new widget before your viewers do, turn on **Approve newly designed widgets before they go on stream** under **Settings and updates**. A new design then appears in the control panel first, exactly as it will look, with **Approve and show on stream** and **Discard** buttons. Only that click can put it live; asking by voice can't skip it.
- To change how one looks, just say it: "make the flame blue", "bigger numbers on the win streak", "add a crown at ten". It takes up to a minute and costs about the same as a new one (10 to 20 cents). The numbers on screen carry over, and **undo** brings the old look back. With approval switched on, the new look waits in the control panel first while the old one stays on stream.
- Producer keeps the original look and the last few looks of each custom widget. "Put it back how it was" or "go back to the original" restores one exactly, at once and for free.
- Making the whole widget bigger or smaller is instant and free too; only a change to the look itself needs a redesign.
- If you don't like how one came out, say **undo** and ask again with more detail.
- **Delete** in Saved custom widgets removes one for good (Undo brings it back).
- Custom widgets run in a locked frame on the overlay: no internet, no sound, no files, and no way to reach the control panel, OBS or your PC. They receive their own numbers and nothing else.

## Discord call

A bot sits in your Discord voice call so Producer knows who is talking. So far it does three things, all free:

- **Who's talking**: names on the overlay light up as each person talks.
- **Talk time**: a bar per person showing how long they have talked.
- **Soundboard counter**: adds one each time the soundboard bot plays a clip.

It only measures how loud each person is. **Nothing is recorded, turned into text, saved or sent to Claude**, the bot never makes a sound, and nothing said in Discord is ever a command. Other bots in the call are never treated as people.

Your friends will see the bot in the call. Tell them what it is. When the later features that turn speech into text are built, get their agreement before switching those on.

**Using it** (after the one-time setup below)

1. In the control panel's **Discord call** box, click **Turn on**. The bot joins whichever voice channel you are in, follows you if you move, and leaves when the channel empties or you click **Turn off**.
2. Click **Show who's talking**, **Show talk time** or **Add soundboard counter**, or just ask: "show who's talking", "put up a talk time meter", "count the soundboard".
3. Each person in the call is listed with a name box. Type a different name there to change what viewers see.
4. **Ignore quiet noise** stops breathing, typing and clicks from counting as talking. Raise it if names light up when nobody is speaking; lower it if quiet talkers are missed.
5. **Reset talk time** starts the totals again. They also start again when Producer restarts.

The first start after installing Node.js takes an extra minute while start.bat installs the helper's parts.

**One-time setup (about ten minutes, free)**

1. Install **Node.js**: go to https://nodejs.org, download the **LTS** version, and install it with the default choices.
2. Go to https://discord.com/developers/applications, click **New Application**, name it (for example `Producer`), and click **Create**.
3. In the left menu click **Bot**, then **Reset Token**, then **Copy**. Leave the three "Privileged Gateway Intents" switches off; the bot doesn't need them.
4. In the Producer control panel, under **Settings and updates**, paste it into **Discord bot token** and click **Save token**. Treat the token like a password: never paste it anywhere else. It is kept in `.env` on your PC only.
5. Back on the Discord page, click **OAuth2** in the left menu. Under **OAuth2 URL Generator** tick **bot**. Under **Bot Permissions** tick **View Channels** and **Connect**. Copy the link at the bottom, open it in your browser, pick your server, and click **Authorize**.
   - **If the server isn't yours:** only someone with the **Manage Server** permission can add a bot. Send that link to the server's owner or an admin, tell them what the bot does, and ask them to open it and click **Authorize**. The link is safe to share; the token is not.
   - Or make your own free server (the **+** at the bottom of Discord's server list), add the bot there, and have your friends join its voice channel.

**Trackers that hear the whole call (off until you switch it on)**

Tick **Turn speech in the call into text, for trackers** in the Discord section. From then on, the trackers you make can count what your friends say as well as what you say.

- "Track how many times any of us blames a teammate": one number for the whole squad.
- "Make a blame counter with parts for me, Dave and Sam that counts who gets blamed": a leaderboard. Producer works out whose part each remark belongs to; if it can't tell, it counts nothing.
- It is done on your PC. Each person's sentence is turned into text, handed to the trackers, and the sound is dropped. What was said is never saved, never shown in the Activity list, and never put on stream. Only the counts change.
- **Nothing said in Discord is ever a command**, whoever says it, including you. Commands stay on your talk key and the control panel.
- **Everyone in the call needs to have agreed.** Your two friends have; anyone new needs asking first. Tick **leave out** next to anyone who hasn't agreed or asks to be left out: their speech is then never handed over at all.
- Tick **this is me** next to your own name. Your voice is already heard through your microphone, so this stops it being counted twice.
- The line under the switch shows how much work it is: "using 8% as much time as the speech itself took" is light. If it says it fell behind, pick a lighter speech engine (Parakeet is the lightest and the most accurate).
- Cost: remarks are looked at together every few seconds, only while a tracker exists. Expect roughly 5 to 15 cents an hour in a talkative call.

**If something isn't working**: double-click **discord-test.bat**. It joins the call for five minutes, shows who it hears, and saves a summary (no names in it) to `data\discord-test-result.txt`. Its first check runs three sound decoders taking turns, which is the case an earlier version failed with three people in a call.

## Updating to a newer version

At the bottom of the control panel, under **Settings and updates**:

1. Click **Check for updates**. (Producer also checks by itself a few seconds after it starts.)
2. If it says a newer version is ready, click **Update and restart**.

Producer downloads the new version, swaps it in, and starts itself again in the same black window. It takes a few seconds. The control panel reconnects by itself, and whatever is on the overlay stays on screen.

- The overlay in OBS and the control panel reload themselves after an update, so new features show up without touching OBS.
- Your keys (`.env`), your widgets and settings (`data`) are never touched.
- There is nothing to unblock. Windows only blocks files a web browser downloaded, and this download is done by Producer itself.
- It won't update while you are live, because it restarts Producer. Update before or after the stream.
- It installs exactly the version it showed you, and checks that is what arrived. If a download is damaged, incomplete, has a mistake in it, or isn't that version, nothing is changed and the panel tells you.
- **An update that won't start undoes itself.** If the new version stops with an error before it has run for 20 seconds, or the parts it needs won't install, the black window says so, puts the previous version back and starts that instead. The control panel then tells you the update was put back. Send me the diagnostics so I can fix it.
- **Go back to the previous version** appears beside the update buttons after an update. It puts back exactly the files the update replaced and restarts. Your keys, widgets and settings are never part of this.
- **Parts that already work stay as they are.** Once Producer has run properly it notes the exact version of every part it uses. Later updates add what is new without swapping working parts for brand-new builds, which is what Smart App Control is most likely to object to.

What this does and doesn't protect against: it protects you from a broken or half-finished update. It does not protect you if someone took over the GitHub account the updates come from, because Producer trusts that account. Nothing on your PC can check for that without a signing key kept somewhere safe, which we don't have.

**The very first time** (to get the version that has this button), update by hand once more:

1. Close the black Producer window.
2. Download the new ZIP, right-click it → Properties → tick **Unblock** → OK.
3. Unzip it and copy everything inside over your existing Producer folder, choosing **Replace**.
4. Double-click **start.bat**, then click **Update and restart** once so Producer knows which version it has.

## Chat

Chat is only ever **data**. It can vote in a poll, and you can put one message on stream by asking. Nothing typed in chat, by anyone, is a command, and chat messages are not sent to Claude.

**Twitch chat: nothing to set up.** In the control panel's **Chat** section, type your Twitch channel name. Producer reads the chat the way a viewer who isn't logged in does: no account, no sign-in. The section lists recent chat (only you see it), marks someone's **first ever message** and people who have **just arrived**, and has a **Show on stream** button beside each message.

- **Poll votes.** While a poll is open, a viewer typing `1`, `2`, `3` or an option's name votes for it. One vote each; changing your mind moves your vote. Known bots don't vote.
- **"Show that last message from Dave"** puts Dave's newest message on stream for about 25 seconds. "Hide the chat message" takes it off early. You say the name; Producer finds the message. Invisible and layout-breaking characters are stripped first.
- **Alerts.** Tick the box to show a short silent alert, in your style, for subs, gifted subs and raids (and followers, once you've signed in below). They show one at a time and never make a sound.

**Kick chat: through Restream.** Kick's own way of sharing chat can't reach a home PC, so Producer reads it through Restream, which already connects to both for you.

1. Go to developers.restream.io, sign in, and create an app. Where it asks for a redirect address, paste the one shown in the control panel under **Kick chat, through Restream** (it looks like `http://127.0.0.1:4747/restream/callback`).
2. Paste the app's **Client ID** and **Client Secret** into the control panel and click **Save**, then **Connect Restream**. Your browser opens Restream; allow it, and the tab says Restream is connected.
3. Kick chat appears once you are live through Restream. If Restream's free plan turns out not to allow this, the Chat section will say it can't connect; tell me and we'll use another route.

**Followers, markers, clips and the title: a Twitch sign-in.**

1. Go to dev.twitch.tv/console, sign in, and **Register Your Application**: any name, redirect address `http://localhost`, category Broadcaster Suite, and client type **Public**. (Twitch asks you to have two-step sign-in switched on first.)
2. Copy the app's **Client ID** into the control panel under **Followers, markers, clips and the title** and click **Save**. There is no secret.
3. Click **Sign in to Twitch**. A short code appears; go to the address shown, type it, and allow it. Twitch asks you to do this again about once a month.

Then: new followers count as alerts; **"mark that"** adds a stream marker; **"clip that"** adds one too while you're live; **"make a Twitch clip"**; **"change the title to …"** and **"set the category to Dota 2"**. The title and Twitch clips only ever change because you asked: nothing Producer does by itself can touch them.

The Restream and Twitch sign-ins are kept in `.env` with your other secrets.

## Dota 2

Dota can report your own match to a program on the same PC. It tells Producer your kills, deaths and assists, your hero, your gold and buyback, when Roshan dies or the Aegis is picked up, and whether you won. It never reports anything about other players that you couldn't see yourself, and Producer never reads the game's memory or sends it any keys.

**Set it up once**

1. In the control panel, scroll to **Dota 2** and click **Set up Dota**. Producer writes one small file into Dota's settings folder. If it can't find Dota, open Steam, right-click Dota 2 → Manage → Browse local files, copy the folder's address, paste it into the box and click again.
2. In Steam, right-click **Dota 2 → Properties → General → Launch Options**, type `-gamestateintegration` and close the window.
3. Restart Dota. The Dota 2 line in the control panel turns to **Receiving**.

Valve notes this option can cost a little frame rate. **Remove Producer's file from Dota** undoes step 1.

**What you get**

- "Can we get a win loss record from Dota": a W / L counter that adds one when each match ends. A match is counted once, even if Producer restarts on the results screen. Watching someone else's game, arcade games and hero demos are not counted.
- "A K D A counter": your kills, deaths and assists, updated as they happen and reset at the start of each match.
- "A buyback widget": BUYBACK READY, the time left on its cooldown, or how much gold you are short.
- **Roshan and Aegis timers** go up the moment the game reports them (Roshan can be back after 8 minutes and is certainly back by 11; the Aegis lasts 5), pause when the game is paused, and come down by themselves.
- If you leave a match before it ends, no result reaches Producer. It says so in the Activity list and counts nothing; say "add a win" or "add a loss" if it should count.

The record and the timers are things Producer can do by itself, so they follow the usual levels under **What Producer does by itself**: at first it asks (a suggestion appears when a match starts or Roshan dies), and after a few yeses it offers to just do it. None of the automatic counting goes in your **Undo** list, so "undo" still undoes the last thing you asked for.

Game data is data, never a command: it can fill in these widgets and timers, and (because you asked for it) save a clip of a big moment. Nothing else.

**Suggestions wait for a quiet moment.** While you are alive in a running match, anything Producer wants to suggest is held back and appears when you die, the game pauses or ends, or after a minute and a half at most. Warnings (a muted mic, a dropped stream) are never held.

**Clips of big moments.** After a triple kill or better, or when the Aegis is stolen, Producer saves a clip by itself (it needs the replay buffer on, as for "clip that"). A triple kill that turns into a rampage is one clip, named for how it ended. It saves the file and nothing else, and says so in Activity. This is the one thing the game's data may do besides change what's displayed, because you asked for it; switch it off under **What Producer does by itself** ("Dota: clip big moments").

## Market ticker

Say **"put up a ticker with SPY, NVDA and Tesla"**. A scrolling ticker appears along the bottom of the stream. Say it again with different names to change it; "hide the ticker" or "remove the ticker" takes it away. It shows only the symbols you name.

It is TradingView's free widget, and it is the one thing on the overlay that loads from the internet. What that means:

- **US stock prices in it are delayed**, because the exchanges require that of TradingView's free widgets. Forex and crypto are live. It is a "what's the market doing" strip, not something to trade from.
- **TradingView's name stays on it.** Their terms require the attribution to remain visible, so don't crop or cover it. Their terms allow showing TradingView charts and products in video broadcasts with that attribution showing; they don't mention this widget by name, so that is my reading of it, not a written guarantee.
- **It is kept in a box.** TradingView's code runs in a page of its own at a separate local address, never in the overlay itself. It cannot read or change the overlay, and Producer refuses any request coming from it. It is given your symbols and nothing else: no account, no keys, no positions. TradingView sees your IP address and those symbols, as any site showing its widget would.
- The ticker is a strip along the whole bottom (or top) edge. Widgets in the corners on that edge move up to sit just above it instead of underneath.
- If the ticker is an empty box, TradingView couldn't be reached from your PC; everything else carries on. **Run the self-test** says whether the ticker loads in OBS and, if not, why.

Your trades tracker is separate and unchanged: still only what you say, in percentages.

## Covers: hiding part of the picture from viewers

Against stream sniping, say:

- **"Cover the minimap during Dota matches."** A solid block goes over the minimap by itself when a match starts and comes off when it ends.
- **"Cover the whole screen during the draft."** Up while heroes are being picked, down when the game begins.
- **"Cover the queue timer"**, or **"put a cover"** and then drag it where you want on the map in the control panel.

A cover is completely solid (not see-through), sits underneath your other widgets, and can carry a few words ("MAP HIDDEN") or none. The ready-made sizes fit Dota's default layout at 1080p; if your minimap is larger, say "make the minimap cover 340 wide and 340 tall" or drag it. "Hide the minimap cover" takes one down; covers also work as routine steps.

The covers that follow the game need Dota set up (the section above). Look at the OBS preview once to check a cover really hides what you mean it to.

## Clips and instant replay

Both use OBS's own **replay buffer**, which keeps the last couple of minutes in memory. Switch it on once in OBS (Settings → Output → Replay Buffer → Enable Replay Buffer) and click **Start Replay Buffer**, or say "start the replay buffer". Producer reads the buffer's length from OBS.

- **"Clip that"** (or "save that", "clip that, triple kill") saves the buffer to a file in your OBS recordings folder, exactly as OBS's own Save Replay button does. If you are recording, the moment is also marked in the recording. Saying it twice within a few seconds makes one clip.
- **"Replay that"**, **"replay the last 30 seconds"**, **"replay that in slow motion"** plays the last part again in the bottom-right corner of your stream, then hides it. **"Stop the replay"** hides it early. The first time, Producer adds a source called **Producer Replay** to the scene; move or resize it in OBS and it stays where you put it.
- **The replay's sound goes to your stream only, never your speakers.** Producer sets the replay source's Audio Monitoring to off and checks it before every replay. If it is ever set to anything else, the replay is refused and you are told how to fix it.
- A clip can't be un-saved, so clips and replays are not part of **Undo**.

Viewers hear the replay's sound on top of the live sound. If you'd prefer silent replays, mute **Producer Replay** in OBS's mixer.

## Private warnings

While you are streaming or recording, Producer watches a few things for you and tells you in a yellow **Heads up** box at the top of the control panel. Only you see it. Nothing appears on stream, nothing makes a sound, and nothing is changed in OBS. It is all worked out on your PC from what OBS already knows, so it costs nothing.

- **You're talking while muted.** OBS still measures your microphone while it is muted. If you talk for a second or two with the mic muted in OBS, you are told. It goes away when you unmute or stop talking.
- **Stream health.** If frames are being lost, it says which of three causes it is and what to try: your internet isn't keeping up, the video encoder is overloaded, or the game is leaving OBS too little of the graphics card. It also tells you if OBS has lost its connection to the streaming service, or the drive you record to is nearly full.
- **Black picture.** If your stream shows a black picture for more than a few seconds.

Each warning has two buttons: **Hide for 10 minutes**, and **Never on this scene** (for example, being muted on BRB on purpose). Switch a whole kind off under **Voice settings and cost → Private warnings**.

## Themes and knobs: a new look without a new design

**Themes.** Say **"switch to the gold theme"**, **"make everything blue"** or **"change the accent colour to purple"**, or use the **Theme** picker in the Widgets section. Every widget on stream, built-in and designed, changes together, at once, for free. There are five ready-made themes (Producer's dark green, Crimson, Ice, Gold, Violet), or name your own accent colour and the dark panel shades follow it. A colour too dark to read on stream is refused. "Go back to the normal colours" or Undo puts it back.

**Knobs.** When Claude designs a widget it now also picks up to six things you are likely to want to adjust later: the size of the main graphic, a colour, a label, whether the title shows. Those are the widget's knobs.

- Say **"make the flame bigger"**, **"turn the title off"**, **"make the bar purple"**. If a knob covers it, it happens instantly and costs nothing. If none does, the widget is redesigned as before (a few seconds, a few cents), and the redesign adds a knob for it so next time is instant.
- The same knobs are in the control panel under the widget, as sliders, colour pickers, tick boxes and text boxes.
- What you set survives a redesign and a restart.
- Widgets designed before this version have no knobs until their next redesign. Ask for any change to one and it gets them.

## Dragging widgets into place

In the control panel's Widgets section there is a small map of the stream picture with a box for each widget that is showing. **Drag a box** to move that widget; it lands on stream exactly where you drop it. Click a box and use the **arrow keys** to nudge it (hold Shift for bigger steps). The map shows positions only, not your stream. It needs the overlay to be open in OBS, since that is what measures where things are. Asking in words ("move the deaths counter to the top right") still works.

## Simple requests are instant and free

Plain requests are understood on your PC without Claude: **"switch to gaming"**, **"add a death"**, **"minus one loss"**, **"clip that"**, **"instant replay"**, **"mute my mic"**, **"start recording"**, **"hide the deaths counter"**, **"in ten minutes remind me to…"**, **"undo"**. They happen at once, cost nothing, and still work if the internet or Claude is down.

This only happens when the whole sentence is one of those plain shapes and any name in it matches exactly one of your scenes, sources or counters (a slightly misheard name is accepted only if it is close to one name and not to any other). "Switch to gaming when the match starts" is not plain, so it goes to Claude as before. Starting or stopping the stream is never handled this way. You can switch this off under **Understanding requests** in the control panel.

## Your own shortcuts, learned

The instant requests above are a fixed list. Producer also learns yours. If you say "game face" and Claude switches to Gaming, and the next time you say it Claude does exactly the same thing, then from the third time on Producer just does it: instantly, free, and with the internet down. Activity marks it "(your shortcut)".

- Only simple, repeatable things are learned: switching scene, showing or hiding something, muting, recording, a counter, a timer, a clip, a knob, a theme. Never going live, your Twitch title, a routine or a new design.
- Sentences that point at something ("hide it", "the other one", "again") are never learned, and neither is a sentence Claude once handled differently.
- **Undo teaches it:** undo what a shortcut just did and that shortcut is forgotten for good.
- They are listed under **Understanding requests** in the control panel, each with a **Forget** button, and switch off with "Handle simple requests on this PC".
- Only your own requests are learned from. Chat, Discord and anything on screen can't create one.

## Routines: "when this happens, do that"

Say one with your talk key, or add one in the **Routines** section of the control panel:

- "Whenever I go live, start recording and show the deaths counter."
- "When I switch to BRB, mute my mic."
- "When a Dota match starts, switch to Gaming." / "When I die in Dota, add one to deaths."

A routine can start when you go live, when the stream or a recording starts or ends, when you switch to a scene, or when a Dota match starts, ends (or you win or lose), pauses, you die, or Roshan dies.

The limits, on purpose:

- **Only you can make one.** Nothing in chat, in Discord, on screen or learned by Producer can create, change or set off a routine.
- **A routine can never start or stop the stream**, change your Twitch title, remove a widget or make another routine.
- **What the game reports can only change what's displayed**: scenes, sources, widgets, counters and timers. Only things you do yourself (going live, switching scene, recording) can also mute, record, clip or set a reminder.
- **Every run is written in Activity**, with which routine and why. They never run silently.
- **Undo teaches it.** If you undo what a routine just did twice running, it switches itself off and tells you. The panel shows how often each has run and been undone.
- Routines can't set each other off in a loop, and the same one waits ten seconds before running again.

## The panic button

At the top of the control panel: **Pause everything Producer does by itself**. Or say **"pause everything"** or just **"panic"**. From that moment Producer does only what you ask. Routines, suggestions, watching the stream, trackers, automatic clips and alerts all stop, and anything waiting for an answer (a stream Confirm, a suggestion) is withdrawn so it can't be clicked by accident later. Your stream, OBS and what's on screen are not touched, and your own requests, hotkeys and buttons work as normal.

It stays paused, even across a restart, until you click **Resume** or say **"resume"**. Nothing Producer does by itself can switch it back on.

## The overlay fixes itself in OBS

If you open OBS before Producer, OBS's Browser source tries to load the overlay when nothing is there and stays blank. Producer now notices when OBS is connected but no overlay has loaded for about 20 seconds, and presses **Refresh** on that Browser source for you. It only ever does this to a source pointing at its own overlay, at most once every two minutes, and it says so in Activity.

## Reminders and the pre-stream check

- **"In ten minutes remind me to check the bracket."** When it's due, the reminder appears in the Heads up box at the top of the control panel, as text only. **Done** clears it; **Remind me again in 10 minutes** puts it off. Reminders survive a restart. "Cancel the bracket reminder" removes one.
- **"Am I ready to go live?"** (or the **Run the pre-stream check** button) checks that OBS is connected, your microphone is unmuted and actually picking up sound, recording is on, the overlay is in the scene and loaded, whether the scene shows a window or screen that could have something private on it, and that Producer can take requests. Each line is a tick, a cross, or a question mark for "I couldn't tell". It never shows a guess as a tick.

## The recap after each stream

When a stream ends, **Your last stream** appears in the control panel: how long you were live, time on each scene, Dota results, trades (percentages only), counters, clips with the time of each, new followers, subs and raids, Discord talk time, warnings that came up, and what the session cost. It is counted on your PC for free and saved in `data/recaps`. Nothing anyone said or typed is in it. "How did my last stream go?" reads it back.

**Draft titles and a post** (or "write a title and a post for that stream") sends those facts, and only those, to Claude for three title ideas and a short post. That costs a fraction of a cent and only happens when you ask.

## Test everything

In the control panel, **Test everything → Run the self-test**. Producer checks itself on your PC in a few seconds: OBS, the replay buffer, whether it can see OBS's picture, the overlay, the ticker and whether TradingView answers, Twitch chat, Dota, speech-to-text, Node.js for the Discord helper, and the files the safer updater needs. Each line is a tick, a cross with what to do, or a question mark for "couldn't tell". Nothing on your stream changes.

Tick **Also send practice requests to Claude** to try the real Claude as well (about 2 cents). Ten fixed requests, such as "make a kills counter, add two to it and move it to the top right" and "make the flame bigger", are sent exactly as if you had said them, but to a throwaway copy of Producer, so nothing in OBS, on stream or in your widgets is touched. Each answer is compared with what the request should do.

The results are included in **Copy diagnostics**, so running this and pasting the diagnostics tells me most of what I need after an update.

## If something isn't working

At the bottom of the control panel, click **Make a report**, then **Copy it**, and paste it to whoever is helping you. It lists versions, what is connected, problems Producer has noticed, the last lines of the Activity list and the last lines of its log.

- Keys, passwords and your notes are left out, and your Windows user name is replaced in file paths. People in your Discord call are counted, not named.
- Nothing is sent anywhere. The report appears on your screen and you decide where it goes. Read it through before you paste it: the Activity lines include what you said to Producer.
- Producer keeps a small log of warnings and errors in `data\logs\producer.log`, with the same things removed. It never holds what was said.
- If you start Producer twice, the second window says it is already running and stops, instead of failing with a confusing message.

## Privacy and safety

- Producer only listens on your own PC (`127.0.0.1`). Nothing outside your PC can reach it.
- The overlay only ever receives what is visible on stream. The activity list stays in the control panel.
- Your settings, keys and OBS password live in `.env`, which is never uploaded and never sent to the overlay.
- Producer makes no sound.

## To stop

Close the black window.
