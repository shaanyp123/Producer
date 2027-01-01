"""The Discord call: who is in it, who is talking, and for how long.

Producer starts a small helper (discord/helper.mjs) that sits in the voice
call. This file reads what the helper reports and keeps the numbers the
overlay widgets show.

Everything that arrives from Discord is data. It can light up a name, add to a
talk-time total, or add one to a soundboard counter, and nothing else: there
is no path from here to the part of Producer that carries out requests.

Nothing is recorded or turned into text here. The helper only reports how loud
each person is, ten times a second.
"""

from __future__ import annotations

import asyncio
import logging
import base64
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from .config import Config

# "Ignore quiet noise": how loud (0..1) someone must be to count as talking.
NOISE_LEVELS = {"off": 0.0, "low": 0.01, "medium": 0.02, "high": 0.04}
HOLD_SECONDS = 0.4        # a name stays lit this long after the last loud moment
TICK_SECONDS = 0.1        # the helper reports ten times a second
CLIP_GAP_SECONDS = 1.5    # quiet needed before a bot's next sound counts as a new clip
MAX_PEOPLE = 25
MAX_RESTARTS = 5
_ID = re.compile(r"^\d{5,25}$")


MAX_WAITING = 6     # sentences waiting to be turned into text before the oldest is let go
log = logging.getLogger("producer.discord")


def _name(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:40]


class DiscordBot:
    def __init__(
        self,
        config: Config,
        folder: Path,
        on_change: Callable[[], Awaitable[Any]],
        on_voices: Callable[[], Awaitable[Any]],
        on_clip: Callable[[], Awaitable[Any]],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.folder = folder
        self.on_change = on_change
        self.on_voices = on_voices
        self.on_clip = on_clip
        self.clock = clock
        self.loop: asyncio.AbstractEventLoop | None = None
        self.state = "off"   # off | starting | waiting | joining | joined | error
        self.message = ""
        self.channel = ""
        self.members: dict[str, dict[str, Any]] = {}    # id -> {"name", "bot"}, in joining order
        self.seconds: dict[str, float] = {}             # id -> talk time this session
        self._last_loud: dict[str, float] = {}
        self._talking: set[str] = set()
        self._bot_heard: dict[str, float] = {}
        self._proc: subprocess.Popen | None = None
        self.health = {"packets": 0, "failed": 0}   # from the helper: sound packets seen, and those it couldn't decode
        # Turning speech in the call into text (only when switched on). Set by the server:
        self.to_text: Callable[[Any], str] | None = None                    # sound in, words out, on this PC
        self.on_said: Callable[[str, str], Awaitable[Any]] | None = None     # who said it, and the words
        self.wait_for: Callable[[], bool] = lambda: False                    # True while the talk key needs the engine
        self.text_stats = {"sentences": 0, "heard_seconds": 0.0, "work_seconds": 0.0, "dropped": 0}
        self._sentences: asyncio.Queue | None = None
        self._worker: asyncio.Task | None = None
        self._restarts = 0
        self._last_sent = 0.0
        self._expiry: asyncio.TimerHandle | None = None

    # ---- what the pages see --------------------------------------------------

    def _label(self, user_id: str) -> str:
        return _name(self.config["discord_names"].get(user_id)) or self.members[user_id]["name"] or "Someone"

    def _people(self) -> list[str]:
        return [user_id for user_id, member in self.members.items() if not member["bot"]]

    def voices_view(self) -> dict[str, Any]:
        """For the overlay: display names, who is talking, talk time. No ids, nothing private."""
        return {
            "type": "voices",
            "people": [
                {"name": self._label(i), "talking": i in self._talking, "seconds": round(self.seconds.get(i, 0.0), 1)}
                for i in self._people()
            ],
        }

    def view(self) -> dict[str, Any]:
        """For the control panel."""
        return {
            "on": bool(self.config["discord_on"]),
            "state": self.state,
            "message": self.message,
            "channel": self.channel,
            "noise": self.config["discord_noise"],
            "token_saved": bool(os.environ.get("DISCORD_BOT_TOKEN")),
            "people": [
                {"id": i, "name": self._label(i), "discord_name": self.members[i]["name"]} for i in self._people()
            ],
            "bots": [m["name"] for m in self.members.values() if m["bot"]],
            "health": dict(self.health),
            "transcribe": bool(self.config["discord_transcribe"]),
            "me": self.config["discord_me"] if self.config["discord_me"] in self.members else None,
            "left_out": [i for i in self.config["discord_left_out"] if i in self.members],
            "text": {**self.text_stats, "heard_seconds": round(self.text_stats["heard_seconds"]),
                     "work_seconds": round(self.text_stats["work_seconds"], 1)},
        }

    # ---- switching on and off ------------------------------------------------

    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        if self.config["discord_on"]:
            self._launch()
            await self.on_change()

    async def set_on(self, on: bool) -> None:
        self.config.set("discord_on", bool(on))
        self._restarts = 0
        self.stop()
        if on:
            self._launch()
        await self.on_change()
        await self.on_voices()

    async def restart_if_on(self) -> None:
        if self.config["discord_on"]:
            await self.set_on(True)

    def _launch(self) -> None:
        node = shutil.which("node")
        if not os.environ.get("DISCORD_BOT_TOKEN"):
            self.state, self.message = "error", "Save your Discord bot token below first."
            return
        if not node:
            self.state, self.message = "error", "Node.js isn't installed. Get the LTS version from nodejs.org, then restart Producer."
            return
        if not (self.folder / "node_modules").exists():
            self.state, self.message = "error", "The Discord helper's parts aren't installed yet. Close Producer and run start.bat again."
            return
        self.state, self.message = "starting", ""
        try:
            proc = subprocess.Popen(
                [node, "helper.mjs"],
                cwd=self.folder,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={**os.environ},  # carries the token privately; it is never put on the command line
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError:
            self.state, self.message = "error", "Couldn't start the Discord helper."
            return
        self._proc = proc
        threading.Thread(target=self._read, args=(proc,), daemon=True).start()
        self._tell_helper()

    def _read(self, proc: subprocess.Popen) -> None:
        loop = self.loop
        for raw in proc.stdout:  # type: ignore[union-attr]
            if len(raw) < 20_000 or (len(raw) < 900_000 and raw.startswith(b'{"t":"speech"')):
                loop.call_soon_threadsafe(self._line, proc, raw.decode("utf-8", "replace"))
        proc.wait()
        loop.call_soon_threadsafe(self._exited, proc)

    def stop(self) -> None:
        proc, self._proc = self._proc, None
        self._clear()
        self.state, self.message, self.channel = "off", "", ""
        if proc is None:
            return

        def close() -> None:
            try:
                proc.stdin.write(b"stop\n")  # type: ignore[union-attr]
                proc.stdin.close()           # type: ignore[union-attr]
                proc.wait(timeout=4)
            except Exception:
                proc.kill()

        threading.Thread(target=close, daemon=True).start()

    def _exited(self, proc: subprocess.Popen) -> None:
        if proc is not self._proc:
            return  # one we stopped on purpose
        self._proc = None
        self._clear()
        if self.state != "error":
            if self._restarts < MAX_RESTARTS and self.config["discord_on"]:
                self._restarts += 1
                self.state, self.message = "starting", "The Discord helper stopped. Starting it again…"
                self.loop.call_later(5, lambda: self._proc is None and self.config["discord_on"] and self._relaunch())
            else:
                self.state, self.message = "error", "The Discord helper stopped. Turn it off and on again."
        self._announce(full=True)

    def _relaunch(self) -> None:
        self._launch()
        self._announce(full=True)

    def _clear(self) -> None:
        self.members = {}
        self._talking = set()
        self._last_loud = {}
        self._bot_heard = {}

    def _announce(self, full: bool = False) -> None:
        if self.loop is None:
            return
        if full:
            self.loop.create_task(self.on_change())
        self._last_sent = self.clock()
        self.loop.create_task(self.on_voices())

    # ---- reading the helper --------------------------------------------------
    # Every field is checked and trimmed. Anything unexpected is ignored.

    def _line(self, proc: Any, text: str) -> None:
        if proc is not self._proc:
            return
        try:
            message = json.loads(text)
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        kind = message.get("t")
        if kind == "status":
            self._status(message)
        elif kind == "members":
            self._members(message.get("members"))
        elif kind == "levels":
            self._levels(message.get("l"))
        elif kind == "health":
            self._health(message)
        elif kind == "speech":
            self._speech(message)

    def _health(self, message: dict[str, Any]) -> None:
        """How the listening itself is going: sound packets seen, and how many would not decode."""
        packets, failed = message.get("packets"), message.get("failed")
        if all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in (packets, failed)) and failed <= packets:
            self.health = {"packets": packets, "failed": failed}

    def _status(self, message: dict[str, Any]) -> None:
        state = message.get("state")
        if state not in ("starting", "waiting", "joining", "joined", "error", "stopped"):
            return
        if state == "stopped":
            return
        self.state = state
        self.message = re.sub(r"\s+", " ", str(message.get("message") or "")).strip()[:200]
        self.channel = _name(message.get("channel")) if state in ("joining", "joined") else ""
        if state == "joined":
            self._restarts = 0
        self._announce(full=True)

    def _members(self, members: Any) -> None:
        if not isinstance(members, list):
            return
        fresh: dict[str, dict[str, Any]] = {}
        for member in members[:MAX_PEOPLE]:
            if isinstance(member, dict) and isinstance(member.get("id"), str) and _ID.match(member["id"]):
                fresh[member["id"]] = {"name": _name(member.get("name")), "bot": bool(member.get("bot"))}
        # Keep the order people joined in, so names don't jump around on screen.
        ordered = {i: fresh[i] for i in self.members if i in fresh}
        ordered.update({i: m for i, m in fresh.items() if i not in ordered})
        self.members = ordered
        self._talking &= set(ordered)
        self._announce(full=True)

    def _levels(self, levels: Any) -> None:
        if not isinstance(levels, dict):
            return
        now = self.clock()
        threshold = NOISE_LEVELS.get(self.config["discord_noise"], NOISE_LEVELS["low"])
        for user_id, level in levels.items():
            member = self.members.get(user_id)
            if member is None or isinstance(level, bool) or not isinstance(level, (int, float)) or not 0 <= level <= 1:
                continue
            if member["bot"]:
                # A bot making sound after a quiet spell is one soundboard clip.
                if level > 0:
                    if now - self._bot_heard.get(user_id, -1e9) >= CLIP_GAP_SECONDS and self.loop:
                        self.loop.create_task(self.on_clip())
                    self._bot_heard[user_id] = now
                continue
            if level >= threshold and level > 0:
                self._last_loud[user_id] = now
                self.seconds[user_id] = self.seconds.get(user_id, 0.0) + TICK_SECONDS
        self._refresh()

    def _refresh(self) -> None:
        now = self.clock()
        talking = {i for i, at in self._last_loud.items() if now - at < HOLD_SECONDS and i in self.members}
        changed = talking != self._talking
        self._talking = talking
        if changed or (talking and now - self._last_sent >= 1.0):
            self._announce()
        if talking and self.loop:
            # Make sure a name goes dark even if the helper sends nothing more.
            if self._expiry:
                self._expiry.cancel()
            self._expiry = self.loop.call_later(HOLD_SECONDS + 0.05, self._refresh)

    # ---- turning speech into text ----------------------------------------------
    #
    # Only when you switch it on. Each person's sentence arrives from the helper as sound, is
    # turned into words here on this PC, handed on as data for trackers, and the sound is
    # dropped. Nothing is saved. People you leave out, bots, and (once you say which one is
    # you) your own voice are never handed over by the helper in the first place; your own
    # voice is already heard through your microphone.

    def _skip(self) -> list[str]:
        skip = list(self.config["discord_left_out"])
        if self.config["discord_me"]:
            skip.append(self.config["discord_me"])
        return [i for i in skip if isinstance(i, str) and _ID.match(i)]

    def _tell_helper(self) -> None:
        proc = self._proc
        if proc is None or getattr(proc, "stdin", None) is None:
            return
        order = json.dumps({"transcribe": bool(self.config["discord_transcribe"]), "skip": self._skip()})
        try:
            proc.stdin.write(order.encode() + b"\n")
            proc.stdin.flush()
        except (OSError, ValueError):
            pass

    async def set_transcribe(self, on: Any) -> None:
        self.config.set("discord_transcribe", bool(on))
        self._tell_helper()
        await self.on_change()

    async def set_me(self, user_id: Any) -> None:
        if user_id is not None and (not isinstance(user_id, str) or user_id not in self.members or self.members[user_id]["bot"]):
            raise ValueError("Unknown person.")
        self.config.set("discord_me", user_id)
        self._tell_helper()
        await self.on_change()

    async def leave_out(self, user_id: Any, out: Any) -> None:
        if not isinstance(user_id, str) or not _ID.match(user_id):
            raise ValueError("Unknown person.")
        others = [i for i in self.config["discord_left_out"] if i != user_id]
        self.config.set("discord_left_out", others + [user_id] if out else others)
        self._tell_helper()
        await self.on_change()

    def _speech(self, message: dict[str, Any]) -> None:
        user_id, pcm = message.get("u"), message.get("pcm")
        member = self.members.get(user_id) if isinstance(user_id, str) else None
        if (member is None or member["bot"] or not self.config["discord_transcribe"] or user_id in self._skip()
                or not isinstance(pcm, str) or self.to_text is None or self.on_said is None or self.loop is None):
            return      # checked again here, whatever the helper sent
        if self._sentences is None:
            self._sentences = asyncio.Queue()
        if self._sentences.qsize() >= MAX_WAITING:
            try:
                self._sentences.get_nowait()          # falling behind: let the oldest go, keep up with now
                self.text_stats["dropped"] += 1
            except asyncio.QueueEmpty:
                pass
        self._sentences.put_nowait((user_id, pcm))
        if self._worker is None or self._worker.done():
            self._worker = self.loop.create_task(self._work())

    async def _work(self) -> None:
        while self._sentences is not None and not self._sentences.empty():
            user_id, pcm = self._sentences.get_nowait()
            waited = 0.0
            while self.wait_for() and waited < 5:       # your own request always goes first
                await asyncio.sleep(0.1)
                waited += 0.1
            try:
                import numpy as np

                audio = np.frombuffer(base64.b64decode(pcm), dtype="<i2").astype("float32") / 32768.0
                if len(audio) < 16000 * 0.3 or len(audio) > 16000 * 20:
                    continue
                started = time.monotonic()
                text = await self.loop.run_in_executor(None, self.to_text, audio)
                self.text_stats["sentences"] += 1
                self.text_stats["heard_seconds"] += len(audio) / 16000
                self.text_stats["work_seconds"] += time.monotonic() - started
            except Exception:
                log.warning("Turning a Discord sentence into text failed", exc_info=True)   # the error only, never the words
                continue
            text = re.sub(r"\s+", " ", str(text or "")).strip()[:600]
            if len(text.split()) >= 2 and user_id in self.members and user_id not in self._skip():
                try:
                    await self.on_said(self._label(user_id), text)
                except Exception:
                    log.warning("Passing on a Discord sentence failed", exc_info=True)

    # ---- panel controls ------------------------------------------------------

    async def reset_talk_time(self) -> None:
        self.seconds = {}
        await self.on_voices()

    async def rename(self, user_id: Any, name: Any) -> None:
        if not isinstance(user_id, str) or not _ID.match(user_id):
            raise ValueError("Unknown person.")
        names = {k: v for k, v in self.config["discord_names"].items() if k != user_id}
        if _name(name):
            names[user_id] = _name(name)
        self.config.set("discord_names", names)
        await self.on_change()
        await self.on_voices()

    async def set_noise(self, level: Any) -> None:
        if level not in NOISE_LEVELS:
            raise ValueError("Unknown setting.")
        self.config.set("discord_noise", level)
        await self.on_change()
