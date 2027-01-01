"""Live chat, read as data and never as commands.

Chat arrives from wherever it is being read (Twitch with no sign-in, Kick through
Restream) and is turned into one plain shape here. From then on nothing cares
which platform a message came from.

What chat can do, and it is the whole list:

- count as a vote in a poll that is open ("1", "2", or the option's name)
- be shown on stream, one message at a time, when YOU ask for it by name
- put up a short silent alert for a new follower, subscriber or raid, if you've switched those on
- appear in the control panel's private chat list

Nothing a viewer types is ever read as an instruction, by Producer or by Claude.
Chat text is not sent to Claude at all by anything in this file: when you say
"show that message from Dave", Claude only passes on the name you said, and this
code finds the message.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import time
import unicodedata
from collections import deque
from typing import Any, Callable

from .config import Config
from .core import Core
from .events import Events
from .state import ActionError

log = logging.getLogger("producer.chat")

MAX_TEXT = 300
MAX_NAME = 30
KEEP = 300                       # recent messages kept in memory; none are saved
ALERT_SECONDS = 7
ALERT_GAP = 1.5                  # a breath between two alerts, so they never overlap
FEATURE_SECONDS = 25
KNOWN_BOTS = {"nightbot", "streamelements", "streamlabs", "moobot", "fossabot", "wizebot", "botrix", "kickbot", "sery_bot", "soundalerts"}
TWITCH_CHAT = "wss://irc-ws.chat.twitch.tv:443"
ALERT_WORDS = {"follow": "NEW FOLLOWER", "sub": "NEW SUB", "resub": "RESUB", "gift": "GIFTED SUB", "raid": "RAID"}


def clean(text: Any, limit: int = MAX_TEXT) -> str:
    """Chat text made safe to show: no invisible or control characters, no layout tricks, no runaway length."""
    out = []
    for char in str(text or ""):
        kind = unicodedata.category(char)
        if kind in ("Cc", "Cf", "Co", "Cs", "Cn") or char in "\u2028\u2029":
            out.append(" " if kind == "Cc" else "")
        elif kind == "Mn" and out and unicodedata.category(out[-1][-1:] or "a") == "Mn" and len(out) > 2 and unicodedata.category(out[-2][-1:] or "a") == "Mn":
            continue             # piles of stacked marks ("zalgo") that spill over the rest of the screen
        else:
            out.append(char)
    return re.sub(r"\s+", " ", "".join(out)).strip()[:limit]


class Chat:
    def __init__(self, core: Core, config: Config, events: Events | None = None,
                 now: Callable[[], float] = time.time) -> None:
        self.core = core
        self.config = config
        self.events = events or Events()
        self.now = now
        self.messages: deque[dict[str, Any]] = deque(maxlen=KEEP)
        self.sources: dict[str, dict[str, Any]] = {}        # "twitch" / "kick" -> state and a plain-English line
        self._seen: set[str] = set()                        # who has spoken this session
        self._votes: dict[str, dict[str, int]] = {}         # poll id -> who -> which option
        self._dupes: deque[str] = deque(maxlen=400)
        self._alerts: asyncio.Queue | None = None
        self._alert_task: asyncio.Task | None = None
        self._feature_task: asyncio.Task | None = None
        self.counts = {"messages": 0, "votes": 0}

    # ---- everything that arrives comes through here -----------------------------

    def receive(self, platform: str, name: Any, text: Any = "", user_id: Any = None, message_id: Any = None,
                kind: str = "message", first: bool = False, detail: str = "") -> dict[str, Any] | None:
        """One thing from chat: a message, or a follow, sub or raid. Data only."""
        name, text = clean(name, MAX_NAME), clean(text)
        if not name or kind not in ("message", *ALERT_WORDS):
            return None
        key = f"{platform}:{message_id}" if message_id else f"{platform}:{name.casefold()}:{kind}:{text}:{int(self.now() // 3)}"
        if key in self._dupes:
            return None          # the same thing reported twice (two ways of reading one chat)
        self._dupes.append(key)
        who = f"{platform}:{user_id or name.casefold()}"
        entry = {
            "id": f"m{len(self._dupes)}-{random.randrange(10**6)}", "platform": platform, "name": name, "text": text,
            "kind": kind, "at": self.now(), "bot": name.casefold() in KNOWN_BOTS,
            "first": bool(first), "arrived": kind == "message" and who not in self._seen, "detail": clean(detail, 60),
        }
        self.messages.append(entry)
        if kind == "message":
            self.counts["messages"] += 1
            self._seen.add(who)
            if not entry["bot"]:
                self._vote(who, text)
        else:
            self.events.announce(f"chat.{kind}", platform=platform, who=name)
            if self.config["chat_alerts"] and (self.config["chat_alert_kinds"] or {}).get(kind, True):
                self._alert(entry)
        return entry

    # ---- votes --------------------------------------------------------------------

    def _vote(self, who: str, text: str) -> None:
        """A chat message that is a number or an option's name counts as that person's vote. One each; the last one wins."""
        word = text.strip().casefold().lstrip("!#")
        if not word or len(word) > 40:
            return
        for widget in list(self.core.store.widgets.values()):
            if widget["kind"] != "poll" or not widget.get("open") or not widget.get("visible", True):
                continue
            labels = [option["label"].casefold() for option in widget["options"]]
            choice = None
            if word.isdigit() and 1 <= int(word) <= len(labels):
                choice = int(word) - 1
            elif word in labels:
                choice = labels.index(word)
            if choice is None:
                continue
            votes = self._votes.setdefault(widget["id"], {})
            before = votes.get(who)
            if before == choice:
                continue
            votes[who] = choice
            self.core.store.poll_feed(widget["id"], add=choice, take=before)
            self.counts["votes"] += 1
            self._changed()

    # ---- showing a message on stream, when the streamer asks ----------------------

    def find(self, who: Any = "", words: Any = "") -> dict[str, Any]:
        """The newest chat message from someone whose name has this in it (and, if given, containing these words)."""
        who, words = clean(who, MAX_NAME).casefold().lstrip("@"), clean(words, 60).casefold()
        for entry in reversed(self.messages):
            if entry["kind"] != "message" or entry["bot"]:
                continue
            squashed = re.sub(r"[^a-z0-9]", "", entry["name"].casefold())
            if who and who not in entry["name"].casefold() and re.sub(r"[^a-z0-9]", "", who) not in squashed:
                continue
            if words and words not in entry["text"].casefold():
                continue
            return entry
        if not self.messages:
            raise ActionError("I haven't seen any chat messages yet.")
        raise ActionError(f"I can't find a recent chat message from “{who}”." if who else "I can't find that chat message.")

    def feature(self, who: Any = "", words: Any = "", message_id: Any = None) -> str:
        entry = next((m for m in self.messages if m["id"] == message_id), None) if message_id else self.find(who, words)
        if entry is None or entry["kind"] != "message":
            raise ActionError("That chat message has gone.")
        store = self.core.store
        if not store.has_feed("chat.featured"):
            store.apply({"type": "widget.create", "kind": "note", "title": "Chat", "text": "…", "feed": "chat.featured", "slot": "bottom-left"})
            store.drop_last_undo()
        store.feed_note("chat.featured", entry["name"], entry["text"], visible=True)
        if self._feature_task:
            self._feature_task.cancel()
        try:
            self._feature_task = asyncio.get_running_loop().create_task(self._hide_feature())
        except RuntimeError:
            pass
        return f"Showing {entry['name']}'s message on stream"

    def unfeature(self) -> str:
        if self._feature_task:
            self._feature_task.cancel()
        if not self.core.store.feed_note("chat.featured", None, None, visible=False):
            raise ActionError("No chat message is showing.")
        return "Took the chat message off the stream"

    async def _hide_feature(self) -> None:
        await asyncio.sleep(FEATURE_SECONDS)
        if self.core.store.feed_note("chat.featured", None, None, visible=False):
            await self.core.notify()

    # ---- short silent alerts ----------------------------------------------------------

    def _alert(self, entry: dict[str, Any]) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self.core.paused:
            return               # "pause everything" is on: noted in the list, not shown on stream
        if self._alerts is None:
            self._alerts = asyncio.Queue(maxsize=30)
        if self._alerts.full():
            return               # a flood (a follow-bot attack): the rest are simply not shown
        self._alerts.put_nowait(entry)
        if self._alert_task is None or self._alert_task.done():
            self._alert_task = loop.create_task(self._show_alerts())

    async def _show_alerts(self) -> None:
        store = self.core.store
        while self._alerts is not None and not self._alerts.empty():
            entry = self._alerts.get_nowait()
            if not store.has_feed("chat.alert"):
                store.apply({"type": "widget.create", "kind": "note", "title": "Alert", "text": "…", "feed": "chat.alert", "slot": "top-right"})
                store.drop_last_undo()
            text = entry["name"] + (f" ({entry['detail']})" if entry["detail"] else "")
            store.feed_note("chat.alert", ALERT_WORDS[entry["kind"]], text, visible=True)
            await self.core.notify()
            await asyncio.sleep(ALERT_SECONDS)
            store.feed_note("chat.alert", None, None, visible=False)
            await self.core.notify()
            await asyncio.sleep(ALERT_GAP)

    # ---- connections ---------------------------------------------------------------------

    def status(self, source: str, state: str, note: str = "") -> None:
        if self.sources.get(source) != {"state": state, "note": note}:
            self.sources[source] = {"state": state, "note": note}
            self._changed()

    def _changed(self) -> None:
        try:
            asyncio.get_running_loop().create_task(self.core.notify())
        except RuntimeError:
            pass

    def view(self) -> dict[str, Any]:
        recent = [m for m in self.messages if not m["bot"]][-40:]
        return {
            "sources": self.sources,
            "twitch_channel": self.config["twitch_channel"] or "",
            "alerts": bool(self.config["chat_alerts"]),
            "counts": dict(self.counts),
            "messages": [{k: m[k] for k in ("id", "platform", "name", "text", "kind", "first", "arrived", "detail")} for m in reversed(recent)],
        }


# ---- Twitch, with no sign-in -------------------------------------------------------
#
# Twitch lets anyone read a channel's chat without an account (this is how chat shows for
# viewers who aren't logged in). It gives messages, who is new, and sub and raid notices.
# It does not give follows; those need the Twitch app.

_UNESCAPE = {"s": " ", ":": ";", "\\": "\\", "r": "", "n": ""}


def parse_irc(line: str) -> dict[str, Any] | None:
    """One line of Twitch chat, taken apart. None if it isn't one we understand."""
    tags: dict[str, str] = {}
    if line.startswith("@"):
        raw, _, line = line[1:].partition(" ")
        for pair in raw.split(";"):
            key, _, value = pair.partition("=")
            tags[key] = re.sub(r"\\(.)", lambda m: _UNESCAPE.get(m.group(1), m.group(1)), value)
    prefix = ""
    if line.startswith(":"):
        prefix, _, line = line[1:].partition(" ")
    head, _, trailing = line.partition(" :")
    parts = head.split()
    if not parts:
        return None
    return {"tags": tags, "nick": prefix.split("!")[0], "command": parts[0], "args": parts[1:], "text": trailing}


def from_twitch(line: str) -> dict[str, Any] | None:
    """Turn one Twitch chat line into the arguments for Chat.receive, or None if it is nothing to pass on."""
    parsed = parse_irc(line)
    if parsed is None:
        return None
    tags, command = parsed["tags"], parsed["command"]
    if tags.get("source-room-id") and tags.get("source-room-id") != tags.get("room-id"):
        return None              # a message from another channel's chat, shared into this one
    name = tags.get("display-name") or tags.get("login") or parsed["nick"]
    if command == "PRIVMSG":
        text = parsed["text"]
        if text.startswith("\x01ACTION ") and text.endswith("\x01"):
            text = text[8:-1]
        return {"platform": "twitch", "name": name, "text": text, "user_id": tags.get("user-id"), "message_id": tags.get("id"),
                "first": tags.get("first-msg") == "1"}
    if command == "USERNOTICE":
        kind = {"sub": "sub", "resub": "resub", "subgift": "gift", "submysterygift": "gift", "raid": "raid"}.get(tags.get("msg-id", ""))
        if kind is None:
            return None
        detail = ""
        if kind == "raid" and tags.get("msg-param-viewerCount", "").isdigit():
            detail = f"{tags['msg-param-viewerCount']} viewers"
        elif kind == "resub" and tags.get("msg-param-cumulative-months", "").isdigit():
            detail = f"{tags['msg-param-cumulative-months']} months"
        elif kind == "gift" and tags.get("msg-param-recipient-display-name"):
            detail = f"to {tags['msg-param-recipient-display-name']}"
        name = tags.get("msg-param-displayName") or name if kind == "raid" else name
        return {"platform": "twitch", "name": name, "user_id": tags.get("user-id"), "message_id": tags.get("id"), "kind": kind, "detail": detail}
    return None


async def read_twitch(chat: Chat, channel: Callable[[], str], url: str = TWITCH_CHAT, retry: float = 5.0) -> None:
    """Stay connected to one Twitch channel's chat for as long as Producer runs. Reads only; it cannot send."""
    from websockets.asyncio.client import connect
    from websockets.exceptions import ConnectionClosed

    wait = retry
    while True:
        name = re.sub(r"[^a-z0-9_]", "", (channel() or "").strip().lower().lstrip("#"))[:25]
        if not name:
            chat.status("twitch", "off", "Type your Twitch channel name to read its chat.")
            await asyncio.sleep(2)
            continue
        try:
            async with connect(url, open_timeout=10, max_size=64 * 1024, proxy=None) as ws:
                await ws.send("CAP REQ :twitch.tv/tags twitch.tv/commands")
                await ws.send(f"NICK justinfan{random.randrange(10000, 99999)}")    # Twitch's name for "a viewer who isn't logged in"
                await ws.send(f"JOIN #{name}")
                chat.status("twitch", "on", f"Reading chat from twitch.tv/{name}")
                wait = retry
                while True:
                    try:
                        data = await asyncio.wait_for(ws.recv(), 20)
                    except asyncio.TimeoutError:
                        if channel().strip().lower().lstrip("#") != name:
                            break                              # the channel name was changed: connect to the new one
                        continue
                    for line in str(data).split("\r\n"):
                        if line.startswith("PING"):
                            await ws.send("PONG" + line[4:])
                        elif line:
                            found = from_twitch(line)
                            if found and chat.receive(**found):
                                chat._changed()
                    if channel().strip().lower().lstrip("#") != name:
                        break
        except asyncio.CancelledError:
            raise
        except (OSError, ConnectionClosed, asyncio.TimeoutError, ValueError):
            chat.status("twitch", "waiting", "Can't reach Twitch chat right now. Trying again by itself.")
        except Exception:
            log.warning("Reading Twitch chat failed", exc_info=True)
            chat.status("twitch", "waiting", "Reading Twitch chat hit a problem. Trying again by itself.")
        await asyncio.sleep(wait)
        wait = min(wait * 2, 60)
