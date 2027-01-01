"""How much each automatic behaviour may do without asking.

Every behaviour has one of four levels:

    off      never
    suggest  ask in the control panel first (where every new behaviour starts)
    tell     do it, and say so in the Activity list
    silent   do it without a notice (it is still listed on the Memory page)

Only clicks in the control panel change a level. After the streamer has accepted
a behaviour's suggestions several times in a row, the panel offers to move it
from "suggest" to "tell". Nothing ever moves to "silent" unless they pick it.

Starting or stopping the stream can't be done from here at all, at any level.
"""

from __future__ import annotations

import inspect
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

LEVELS = ("off", "suggest", "tell", "silent")
LEVEL_NAMES = {"off": "Off", "suggest": "Suggest", "tell": "Do it and tell me", "silent": "Do it silently"}
ACCEPTS_BEFORE_OFFER = 3
ACCEPTS_AFTER_NO = 10         # yeses needed before the offer is made again, once you've said "keep asking"
SUGGESTION_SECONDS = 10 * 60
HOLD_AT_MOST = 90.0           # the longest a suggestion waits for a quiet moment before showing anyway
MAX_SUGGESTIONS = 12


class AutonomyError(ValueError):
    """Shown in the control panel."""


class Autonomy:
    def __init__(self, path: Path | None = None, now=time.time) -> None:
        self.path = path
        self.now = now
        self.behaviours: dict[str, dict[str, Any]] = {}   # id -> name, about, cost (fixed by the program)
        self.saved: dict[str, dict[str, Any]] = {}        # id -> level, streak, accepted, declined, snooze
        self.suggestions: dict[str, dict[str, Any]] = {}
        self.log: Callable[[str], None] = lambda did: None          # set by the server
        self.notify: Callable[[], Awaitable[None]] | None = None    # set by the server
        self._load()

    hold = staticmethod(lambda: False)        # set by the server: True while you're in the middle of the action

    def _held(self, suggestion: dict[str, Any]) -> bool:
        made = suggestion["expires"] - SUGGESTION_SECONDS
        return bool(self.hold()) and self.now() - made < HOLD_AT_MOST

    paused = staticmethod(lambda: False)      # set by the server: True while "pause everything" is on

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for key, row in (data if isinstance(data, dict) else {}).items():
            if isinstance(row, dict) and row.get("level") in LEVELS:
                self.saved[key] = {
                    "level": row["level"],
                    "streak": int(row.get("streak") or 0),
                    "accepted": int(row.get("accepted") or 0),
                    "declined": int(row.get("declined") or 0),
                }

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.saved, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    # ---- behaviours ---------------------------------------------------------

    def register(self, behaviour: str, name: str, about: str, cost: str = "Free", start_at: str = "suggest") -> None:
        """`start_at` is the level a behaviour begins on, for one the streamer has already asked for outright."""
        self.behaviours[behaviour] = {"name": name, "about": about, "cost": cost}
        if start_at in LEVELS and start_at != "silent" and behaviour not in self.saved:
            self.saved[behaviour] = {"level": start_at, "streak": 0, "accepted": 0, "declined": 0}

    def _row(self, behaviour: str) -> dict[str, Any]:
        if behaviour not in self.behaviours:
            raise AutonomyError("That behaviour does not exist.")
        return self.saved.setdefault(behaviour, {"level": "suggest", "streak": 0, "accepted": 0, "declined": 0})

    def level(self, behaviour: str) -> str:
        return self._row(behaviour)["level"]

    def set_level(self, behaviour: Any, level: Any) -> str:
        """Only the control panel calls this."""
        row = self._row(str(behaviour))
        if level not in LEVELS:
            raise AutonomyError("That level does not exist.")
        row["level"] = level
        row["streak"] = 0
        self._save()
        return f"“{self.behaviours[behaviour]['name']}” is now: {LEVEL_NAMES[level]}"

    def record(self, behaviour: str, accepted: bool) -> None:
        """The streamer accepted or turned down one suggestion of this behaviour."""
        row = self._row(behaviour)
        if accepted:
            row["accepted"] += 1
            row["streak"] += 1
        else:
            row["declined"] += 1
            row["streak"] = 0
        self._save()

    def answer_offer(self, behaviour: Any, accept: bool) -> str:
        """The streamer answered "you keep saying yes to this; do it automatically?"."""
        row = self._row(str(behaviour))
        if accept and row["level"] == "suggest":
            return self.set_level(behaviour, "tell")
        # You said keep asking, so the offer is not made again after just a few more yeses.
        row["streak"] = ACCEPTS_BEFORE_OFFER - ACCEPTS_AFTER_NO
        self._save()
        return "OK, it will keep asking."

    # ---- doing things -------------------------------------------------------

    async def propose(self, behaviour: str, text: str, because: str, run: Callable[[], Any]) -> str:
        """Something Producer could do by itself. What happens depends on the behaviour's level.

        `run` does it and returns a line saying what was done. Returns "off", "suggested" or "done".
        """
        level = self.level(behaviour)
        if level == "off" or self.paused():
            return "off"
        if level == "suggest":
            self._expire()
            for old in self.suggestions.values():
                if old["behaviour"] == behaviour and old["text"] == text:
                    return "suggested"  # already asking
            while len(self.suggestions) >= MAX_SUGGESTIONS:
                del self.suggestions[next(iter(self.suggestions))]
            key = secrets.token_hex(4)
            self.suggestions[key] = {
                "id": key, "behaviour": behaviour, "text": text[:200], "because": because[:240],
                "expires": self.now() + SUGGESTION_SECONDS, "run": run,
            }
            await self._changed()
            return "suggested"
        did = await self._run(run)
        if level == "tell":
            self.log(f"{did} (by itself, because {because})" if because else f"{did} (by itself)")
        await self._changed()
        return "done"

    async def answer(self, suggestion_id: Any, accept: bool) -> str:
        """Only the control panel calls this."""
        self._expire()
        suggestion = self.suggestions.pop(str(suggestion_id or ""), None)
        if suggestion is None:
            raise AutonomyError("That suggestion has expired.")
        self.record(suggestion["behaviour"], bool(accept))
        if not accept:
            await self._changed()
            return "OK, not this time."
        try:
            did = await self._run(suggestion["run"])
        finally:
            await self._changed()
        self.log(f"{did} (you said yes)")
        return did

    @staticmethod
    async def _run(run: Callable[[], Any]) -> str:
        result = run()
        if inspect.isawaitable(result):
            result = await result
        return str(result or "Done")

    def _expire(self) -> None:
        now = self.now()
        for key in [k for k, s in self.suggestions.items() if s["expires"] < now]:
            del self.suggestions[key]

    async def _changed(self) -> None:
        if self.notify:
            await self.notify()

    # ---- the control panel --------------------------------------------------

    def view(self) -> dict[str, Any]:
        self._expire()
        rows = []
        for key, info in self.behaviours.items():
            row = self._row(key)
            rows.append({
                "id": key, **info, "level": row["level"], "accepted": row["accepted"], "declined": row["declined"],
                "offer_raise": row["level"] == "suggest" and row["streak"] >= ACCEPTS_BEFORE_OFFER,
            })
        return {
            "levels": LEVEL_NAMES,
            "behaviours": rows,
            # A suggestion made mid-fight waits for a quiet moment (you died, the game paused or ended),
            # or a minute and a half at most, so it isn't one more thing to look at while you're playing.
            "suggestions": [
                {"id": s["id"], "text": s["text"], "because": s["because"],
                 "behaviour": self.behaviours[s["behaviour"]]["name"]}
                for s in self.suggestions.values() if not self._held(s)
            ],
            "held": sum(1 for s in self.suggestions.values() if self._held(s)),
        }
