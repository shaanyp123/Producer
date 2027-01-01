"""Learned shortcuts: a request Claude has handled the same way twice runs on this PC from then on.

The built-in fast path (quick.py) knows a fixed set of plain sentences. This is the
same idea for YOUR sentences. If you say "game face" and Claude switches to the Gaming
scene, and the next time you say it Claude does exactly the same thing, the third time
Producer just does it: instantly, free, and with the internet down.

What keeps it safe:

- Only your own requests (talk key or typed box) are ever learned from. Nothing said
  in chat, in Discord or on screen can create a shortcut.
- Only simple, repeatable actions can be learned: switching scene, showing or hiding
  something, muting, recording, a counter, a timer, a clip, a knob, a theme. Never
  going live, never anything on your Twitch channel, never a routine, never a design.
- A sentence that points at something ("hide it", "the other one", "again") is never
  learned, because what it means changes.
- It must have been handled identically twice. If Claude ever handles the same words
  differently, the words depend on the situation and are never made a shortcut.
- If you undo what a shortcut just did, the shortcut is forgotten for good.
- If a shortcut can't run (the scene was renamed), it is forgotten and Claude handles
  the request as usual.
- Every one is listed in the control panel, with a Forget button.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable

from .config import Config
from .quick import tidy

SAFE = {"obs.scene", "obs.source", "obs.mute", "obs.record", "obs.replay", "obs.replay_stop", "obs.clip", "widget.update", "counter.add",
        "counter.set", "timer.control", "custom.show", "custom.knob", "theme.set", "poll.open", "trades.settings"}
POINTING = {"it", "that", "this", "those", "these", "them", "again", "back", "other", "another", "last", "previous", "next", "same", "one", "here", "there"}
NEEDED = 2                  # identical handlings before a sentence becomes a shortcut
MAX_SHORTCUTS = 150
UNDO_WINDOW = 120.0


def _clean(action: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in action.items() if v is not None}


class Shortcuts:
    def __init__(self, config: Config, now: Callable[[], float] = time.time) -> None:
        self.config = config
        self.now = now
        self._last: tuple[str, float] | None = None

    def _all(self) -> dict[str, dict[str, Any]]:
        stored = self.config["shortcuts"]
        return dict(stored) if isinstance(stored, dict) else {}

    @staticmethod
    def learnable(key: str, actions: list[dict[str, Any]]) -> bool:
        words = key.split()
        if not 3 <= len(key) <= 80 or not words or POINTING & set(words) or not 1 <= len(actions) <= 3:
            return False
        for action in actions:
            if action.get("type") not in SAFE:
                return False
            if action["type"] == "widget.update" and set(action) - {"type", "id", "visible"}:
                return False              # only showing and hiding; moving and resizing depend on where things are now
        try:
            return len(json.dumps(actions)) <= 600
        except (TypeError, ValueError):
            return False

    def find(self, text: str) -> list[dict[str, Any]] | None:
        entry = self._all().get(tidy(text))
        if entry and entry.get("seen", 0) >= NEEDED and not entry.get("never"):
            return [dict(a) for a in entry["actions"]]
        return None

    def learn(self, text: str, actions: list[dict[str, Any]]) -> None:
        """Claude just handled `text` by doing exactly `actions`, cleanly."""
        key, actions = tidy(text), [_clean(a) for a in actions]
        stored = self._all()
        entry = stored.get(key)
        if entry and entry.get("never"):
            return
        if not self.learnable(key, actions):
            if entry:
                stored[key] = {"never": True}      # the same words once did something simple and now don't: leave them to Claude
                self.config.set("shortcuts", stored)
            return
        if entry and entry.get("actions") == actions:
            entry["seen"] = entry.get("seen", 0) + 1
        elif entry:
            stored[key] = {"never": True}          # handled differently this time: the words depend on the situation
        else:
            if len(stored) >= MAX_SHORTCUTS:
                oldest = min(stored, key=lambda k: stored[k].get("at", 0))
                del stored[oldest]
            stored[key] = {"actions": actions, "seen": 1, "runs": 0, "at": self.now()}
        self.config.set("shortcuts", stored)

    def ran(self, text: str) -> None:
        key, stored = tidy(text), self._all()
        if key in stored and "actions" in stored[key]:
            stored[key]["runs"] = stored[key].get("runs", 0) + 1
            self.config.set("shortcuts", stored)
        self._last = (key, self.now())

    def forget(self, text: str, for_good: bool = False) -> None:
        key, stored = tidy(text), self._all()
        if key in stored:
            if for_good:
                stored[key] = {"never": True}
            else:
                del stored[key]
            self.config.set("shortcuts", stored)

    def undone(self) -> None:
        """You said undo. If a shortcut had just run, it got it wrong: forget it for good."""
        last, self._last = self._last, None
        if last and self.now() - last[1] <= UNDO_WINDOW:
            self.forget(last[0], for_good=True)

    def view(self) -> list[dict[str, Any]]:
        def what(action: dict[str, Any]) -> str:
            target = next((str(action[k]) for k in ("scene", "source", "input", "id", "template", "preset", "knob") if action.get(k) is not None), "")
            extra = next((str(action[k]) for k in ("visible", "muted", "active", "delta", "value", "op") if action.get(k) is not None), "")
            return " ".join(x for x in (action["type"].replace(".", " "), target, extra) if x)
        return [{"say": key, "does": "; ".join(what(a) for a in entry["actions"]), "runs": entry.get("runs", 0)}
                for key, entry in self._all().items() if entry.get("seen", 0) >= NEEDED and not entry.get("never") and "actions" in entry]
