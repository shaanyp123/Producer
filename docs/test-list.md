# Test list: everything built since the research

Nothing below has run on your PC yet. It all passes its tests here (221 of them, including a real browser), against stand-ins for OBS, Twitch, Restream, Dota and Claude. Your PC is the real test.

Work down the list in order. Each part says what to do and what you should see. If something doesn't match, note the number and click **Copy diagnostics** in the control panel (under "If something isn't working"), then paste both to me.

## 0. Get the new version

1. Not live. In the control panel, **Settings and updates → Check for updates → Update and restart**.
2. The black window installs a few new pieces the first time (a minute or two). It needs the internet for this.
3. The control panel comes back by itself.

**Two things behave differently from before, on purpose:**

- **Watching the stream now stops on any scene that shows a window or your whole screen** (your Display scene), so nothing private is sent to Claude. To allow a scene, choose **Fine to send** for it under **Seeing the stream**.
- **Simple requests no longer go to Claude.** "Switch to gaming" and "add a death" happen instantly on your PC.

## 0.5 Let Producer test itself first

1. Open OBS as you normally would, with the overlay in your scene.
2. In the control panel, find **Test everything**, tick **Also send practice requests to Claude** (about 2 cents), and click **Run the self-test**. It takes up to a minute.
3. Click **Copy diagnostics** and paste it to me.

That one paste covers a lot of this list: whether the new start-up files arrived, whether OBS, the replay buffer, the overlay, TradingView, Twitch chat, Dota and speech are working, and whether the real Claude handles the new kinds of request (several things at once, routines, knobs, themes, reminders, the ticker). Crosses come with what to do about them. The parts below are still worth doing by hand, because the self-test can't see your stream or hear your voice.

## 1. No setup needed

| # | Do this | You should see |
|---|---|---|
| 1.1 | Say **"switch to Gaming"** (use a real scene name) | It switches at once. Activity shows it. Spending doesn't go up. |
| 1.2 | Make a counter, then say **"add a death"**, **"minus one death"**, **"undo"** | Each happens instantly. |
| 1.3 | Say **"switch to gaming when the match starts"** | This one is not plain, so it takes a second (Claude) and should make a routine (see 6). |
| 1.4 | Say one request with three parts: **"make a kills counter, add two to it and move it to the top right"** | All three happen. Activity says "(finished in N steps)". |
| 1.5 | Hold the talk key for a very short word, ten times | It hears you every time. The Talk section shows "missed key" only if Windows dropped one. |
| 1.6 | In **Widgets**, drag a box on the little map | The widget moves on stream to where you dropped it. Arrow keys nudge it. |
| 1.7 | Say **"in two minutes remind me to drink water"** | Two minutes later it appears in **Heads up** at the top. No sound. |
| 1.8 | Say **"am I ready to go live?"** | A checklist with ticks, crosses and question marks. Mute your mic in OBS and run it again: the mic line turns to a cross. |
| 1.9 | Mute your mic in OBS and talk for a few seconds | "You're talking but … is muted" appears in Heads up. Unmute: it goes away. |
| 1.10 | Double-click start.bat while Producer is already running | It says Producer is already running instead of starting a second copy. |
| 1.11 | Click **Copy diagnostics** | A text report with no keys or passwords in it. |

## 2. Speech: Parakeet

1. In the control panel, set **Speech-to-text for the talk key** to **Parakeet**. First use downloads 650 MB once.
2. Say ten normal requests.

You should see: it answers faster than before and mishears less. If Windows blocks it from loading (Smart App Control), the panel says so and you can pick the old engine again. Tell me if that happens.

## 3. Clips and instant replay

1. In OBS: **Settings → Output → Replay Buffer → Enable**. Producer can do this if you say **"turn on the replay buffer"**.
2. Say **"clip that"**. A file appears in your OBS recordings folder and Activity names it.
3. Say **"instant replay"**. The last few seconds play on stream, with no sound through your speakers. **"Stop the replay"** ends it early.

This was built against a stand-in for OBS, so it is the part most likely to need a fix. Tell me exactly what it says if it refuses.

## 4. Dota 2

1. In the control panel's **Dota 2** section click **Set up**. It writes one small settings file into your Dota folder. Restart Dota.
2. Say **"make a Dota record widget"** and **"make a KDA widget"**.
3. Play a match (a bot match is fine).

You should see: KDA follows the game, the record adds a win or loss at the end, and a Roshan timer is offered when Roshan dies. Also built against a stand-in, so watch for wrong numbers.

## 5. Chat

| # | Do this | You should see |
|---|---|---|
| 5.1 | In **Chat**, type your Twitch channel name | "Reading Twitch chat". Messages appear in the list. No sign-in asked for. |
| 5.2 | Make a poll, then type `1` in your own chat from your phone | One vote. Type `2`: your vote moves. |
| 5.3 | Say **"show that last message from (name)"** | That message shows on stream for about 25 seconds. **"Hide the chat message"** removes it. |
| 5.4 | Type "switch to BRB" or "!undo" in chat | Nothing happens. Chat is never a command. |
| 5.5 | **Kick**: follow "Kick chat, through Restream" in the README's Chat section | After connecting, Kick messages appear once you're live through Restream. If Restream's free plan refuses, the section says it can't connect: tell me. |
| 5.6 | **Twitch sign-in**: follow "Followers, markers, clips and the title" in the README | A short code to type at twitch.tv/activate. Then, while live: **"mark that"**, **"make a Twitch clip"**, **"change the title to test"**. |
| 5.7 | Tick the alerts box and have a friend follow | A short silent alert on stream. |

## 6. Routines

1. Say **"whenever I switch to BRB, mute my mic"**. It appears in the **Routines** section.
2. Switch to BRB. The mic mutes and Activity says which routine did it.
3. Say **"undo"**. Do steps 2 and 3 again. The routine switches itself off and says so.
4. Try **"when a Dota match starts, mute my mic"**. It refuses: the game can only change what's displayed.
5. Try **"whenever I go live, start the stream"** or anything about stopping the stream. It refuses.

## 7. Discord call

1. Run **discord-test.bat** first. It should say the sound decoder is fine with three people talking at once (this was the bug that broke it before).
2. Join the call with both friends. The talking indicator and talk time should follow all three of you.
3. Tick **Turn speech in the call into text, for trackers** in the Discord section, and make a tracker ("count every time someone says gg").
4. Have a friend say it.

You should see: the count goes up, Activity says "(from the Discord call)", and their words appear nowhere. Expected cost with this on: about 5 to 15 cents an hour.

## 8. A real stream

1. Go live as normal (you still click Confirm; nothing else can start or stop the stream).
2. Stream for at least a few minutes with some of the above running.
3. Stop the stream.

You should see: **Your last stream** in the control panel, with length, scenes, results, clips and cost. **Draft titles and a post** writes three titles and a post from those facts (a fraction of a cent).

## 9. Added after your go-ahead: market ticker and Dota clips

| # | Do this | You should see |
|---|---|---|
| 9.1 | Say **"put up a ticker with SPY, NVDA and Tesla"** | A scrolling strip along the bottom with those three and TradingView's mark at the right. US stock prices are delayed. It first failed on your PC because TradingView's newer widget refuses to load; it now uses their standard embed, which shows real prices in a browser on my build machine. **Run the self-test** says whether it loads in OBS. |
| 9.2 | Say **"change the ticker to Bitcoin and SPY"**, then **"hide the ticker"** | It changes, then goes. |
| 9.3 | In a Dota bot match with the replay buffer on, get three kills within about 18 seconds of each other | About six seconds after the last kill, Activity says it saved a clip "(by itself, because you got a triple kill)". |

## 10. Themes and knobs

| # | Do this | You should see |
|---|---|---|
| 10.1 | Say **"switch to the ice theme"** | Every widget turns blue at once. Spending doesn't go up. **"Undo"** puts it back. |
| 10.2 | Pick a colour with **or your own accent** in the Widgets section | Everything follows it, with dark panels to match. |
| 10.3 | Ask for a new designed widget (for example "make me a win streak widget with a flame") | Under it in the control panel there are now sliders or pickers: its knobs. |
| 10.4 | Say **"make the flame bigger"** | It grows instantly, with no "designing" wait and no cost. This is the part that depends on the real Claude choosing the knob over a redesign, so tell me if it redesigns instead. |
| 10.5 | Drag a knob's slider in the control panel | The widget changes on stream as you let go. |

## 11. Safer updates (needs two updates to see)

The update that brings this in is still installed the old way, so the protection starts with the update after it.

| # | Do this | You should see |
|---|---|---|
| 11.1 | Update as in part 0 | The black window comes back as normal. This update also replaces start.bat, which I could not run here (it is a Windows file). **If the window shows an error or closes straight away, that is the thing to tell me first.** |
| 11.2 | Leave Producer running for a minute, then look in the Producer folder under `.venv` | A file called `known-good.txt` listing the parts and their versions. |
| 11.3 | After the next update I send | A **Go back to the previous version** button beside the update buttons. Click it once: Producer restarts on the version before, and the version shown under Settings and updates changes back. Then update again. |

## 12. Panic button, stream limit, and the overlay fixing itself

| # | Do this | You should see |
|---|---|---|
| 12.1 | With a routine set up (part 6), click **Pause everything Producer does by itself**, then do the thing that sets the routine off | Nothing happens by itself. "Add a death" still works. Click **Resume** and the routine works again. |
| 12.2 | Say **"panic"** | The same pause, with the red note at the top of the control panel. |
| 12.3 | Close OBS and Producer. Open **OBS first**, then Producer | The overlay is blank at first. Within about half a minute Activity says it refreshed the overlay for you, and widgets appear. |

## 13. Covers

| # | Do this | You should see |
|---|---|---|
| 13.1 | Say **"cover the minimap during Dota matches"**, then start a bot match | A solid block over the minimap once the match starts, gone when it ends. Check in the OBS preview that it covers the whole map; if not, drag or resize it. |
| 13.2 | Say **"cover the whole screen during the draft"** | The screen is covered while you pick, and clears when the game starts. |

## 14. Learned shortcuts

1. Make up a phrase for something simple, for example say **"game face"** and then, when Claude asks or guesses wrong, "game face means switch to Gaming". Or just use a natural one such as "socials off".
2. Say the same phrase a second time on another occasion. Claude handles it again.
3. Say it a third time.

You should see: the third time is instant, Activity ends with "(your shortcut)", spending doesn't move, and the phrase is listed under **Understanding requests** with a Forget button. Say "undo" straight after a shortcut and it disappears from the list.

## What it costs

- Everything in parts 1, 3, 4, 5, 6 and the recap itself: free. It runs on your PC.
- A request Claude handles: a fraction of a cent, as before, plus about $0.0003 for a final "anything left?" check.
- Discord transcription for trackers: about 5 to 15 cents an hour, only while switched on and only when something is said.
- Titles and a post: a fraction of a cent, only when you ask.

## Not built yet, and why

- **A saved set of your real requests to re-test against** after every change. It needs real requests from your sessions to be worth anything; I can start collecting once you've used this version.

## Decisions you've made

On 1 January 2027: the TradingView ticker, an MIT licence for the repository, automatic clips on Dota moments, and **no private price alerts** (they would have needed an Alpaca account, and Robinhood is the only brokerage connection you allow). The ticker plus your spoken trades is the whole of Markets.
