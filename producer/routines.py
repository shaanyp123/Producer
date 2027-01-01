"""Routines: "when this happens, do that", set by you and run from the events Producer already notices.

    "Whenever I go live, start recording and show the deaths counter."
    "When a Dota match starts, switch to Gaming."
    "When I switch to BRB, mute my mic."

How they are kept safe:

- Only you can make, change or remove one: by a request with your talk key, or in
  the control panel. Nothing Producer learns, hears or reads can.
- A routine can only do things from a short list (below). It can never start or
  stop the stream, change your Twitch title, remove a widget, or make another
  routine. The engine refuses those even if one were somehow stored.
- What sets a routine off decides how much it may do. Things YOU do (going live,
  switching scene, starting a recording) can run anything on the list. Things the
  game reports can only change what is displayed: scenes, sources, widgets,
  counters and timers. Game data never mutes you, records, or clips.
- Chat and Discord cannot set off a routine at all.
- Every run is written in the Activity list, with why. A routine never runs
  silently.
- If you undo what a routine just did, twice running, it switches itself off and
  says so. Runs you leave alone count in its favour; the panel shows both numbers.
- Routines can't chase each other in circles: each waits ten seconds before it can
  run again, a scene change made by a routine doesn't set off another, and no more
  than six run in any minute.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Any, Callable

from .config import Config
from .core import Core
from .events import Events
from .quick import pick
from .state import ActionError

log = logging.getLogger("producer.routines")

MAX_ROUTINES = 30
MAX_STEPS = 6
COOLDOWN = 10.0
PER_MINUTE = 6
UNDO_WINDOW = 90.0          # an undo this soon after a run counts against the routine
UNDOS_TO_SWITCH_OFF = 2

# What can set a routine off: the event, how it reads, and whether it is something you did.
TRIGGERS: dict[str, tuple[str, str, bool]] = {
    "go_live": ("stream.started", "When I go live", True),
    "stream_ends": ("stream.stopped", "When the stream ends", True),
    "recording_starts": ("recording.started", "When recording starts", True),
    "recording_stops": ("recording.stopped", "When recording stops", True),
    "scene_is": ("scene.changed", "When I switch to {scene}", True),
    "dota_match_starts": ("dota.match_started", "When a Dota match starts", False),
    "dota_match_ends": ("dota.match_ended", "When a Dota match ends", False),
    "dota_win": ("dota.match_ended", "When I win a Dota match", False),
    "dota_loss": ("dota.match_ended", "When I lose a Dota match", False),
    "dota_death": ("dota.death", "When I die in Dota", False),
    "dota_roshan": ("dota.roshan_killed", "When Roshan dies", False),
    "dota_paused": ("dota.paused", "When the Dota match is paused", False),
}

# What a routine may do: the step, how it reads, and whether game data may set it off.
STEPS: dict[str, tuple[str, bool]] = {
    "switch_scene": ("switch to {target}", True),
    "show_source": ("show {target}", True),
    "hide_source": ("hide {target}", True),
    "show_widget": ("show the {target} widget", True),
    "hide_widget": ("hide the {target} widget", True),
    "add_to_counter": ("add {amount:g} to {target}", True),
    "reset_counter": ("set {target} back to zero", True),
    "start_timer": ("start the {target} timer", True),
    "reset_timer": ("reset the {target} timer", True),
    "mute": ("mute {target}", False),
    "unmute": ("unmute {target}", False),
    "start_recording": ("start recording", False),
    "stop_recording": ("stop recording", False),
    "clip": ("save a clip", False),
    "remind_me": ("remind me in {amount:g} minutes: {text}", False),
}
NEEDS_TARGET = {"switch_scene", "show_source", "hide_source", "show_widget", "hide_widget", "add_to_counter", "reset_counter",
                "start_timer", "reset_timer", "mute", "unmute"}


class Routines:
    def __init__(self, core: Core, config: Config, events: Events, now: Callable[[], float] = time.time) -> None:
        self.core = core
        self.config = config
        self.now = now
        self._last_run: dict[str, float] = {}
        self._recent_runs: list[float] = []
        self._own_scene_change = 0.0
        self._latest: tuple[str, float] | None = None     # the routine that ran most recently, and when
        for key in {event for event, _, _ in TRIGGERS.values()}:
            events.on(key, self._happened)
        core.after_undo.append(self._undone)

    # ---- making and changing them (only ever from you) -----------------------------

    def _all(self) -> list[dict[str, Any]]:
        return list(self.config["routines"] or [])

    def _describe_step(self, step: dict[str, Any]) -> str:
        if step.get("do") not in STEPS:
            return "do something that isn't on the list"
        return STEPS[step["do"]][0].format(target=step.get("target") or "", amount=step.get("amount") or 1, text=step.get("text") or "")

    def describe(self, routine: dict[str, Any]) -> str:
        when = TRIGGERS[routine["when"]][1].format(scene=routine.get("scene") or "")
        return f"{when}: " + ", then ".join(self._describe_step(s) for s in routine["steps"])

    def create(self, when: Any, steps: Any, scene: Any = None) -> str:
        when = str(when or "")
        if when not in TRIGGERS:
            raise ActionError("I can't set a routine off with that. It can start when you go live, the stream or a recording starts or ends, "
                              "you switch to a scene, or a Dota match starts, ends, pauses, you die, or Roshan dies.")
        by_you = TRIGGERS[when][2]
        routine: dict[str, Any] = {"id": "rt" + secrets.token_hex(3), "when": when, "on": True, "runs": 0, "undone": 0, "strikes": 0}
        if when == "scene_is":
            found = pick(str(scene or ""), self.core.obs.scenes) if self.core.obs.scenes else str(scene or "").strip()[:80]
            if not found:
                raise ActionError(f"There's no scene called “{scene}”.")
            routine["scene"] = found
        if not isinstance(steps, list) or not steps:
            raise ActionError("Say what the routine should do.")
        if len(steps) > MAX_STEPS:
            raise ActionError(f"A routine can have up to {MAX_STEPS} steps.")
        clean = []
        for step in steps:
            if not isinstance(step, dict) or step.get("do") not in STEPS:
                raise ActionError("A routine can switch scene, show or hide a source or widget, change a counter, start or reset a timer, "
                                  "mute or unmute, start or stop recording, save a clip, or set a reminder. Nothing else.")
            do = step["do"]
            if not by_you and not STEPS[do][1]:
                raise ActionError(f"Something the game reports can only change what's displayed, so it can't {self._describe_step({**step, 'target': step.get('target') or 'that'})}.")
            row: dict[str, Any] = {"do": do}
            if do in NEEDS_TARGET:
                target = " ".join(str(step.get("target") or "").split())[:80]
                if not target:
                    raise ActionError("One of the steps doesn't say what it applies to.")
                row["target"] = target
            if do in ("add_to_counter", "remind_me"):
                try:
                    row["amount"] = float(step.get("amount") or (1 if do == "add_to_counter" else 0))
                except (TypeError, ValueError):
                    raise ActionError("One of the steps has an amount that isn't a number.") from None
                if do == "remind_me" and not 0 < row["amount"] <= 720:
                    raise ActionError("Say how many minutes later the reminder should come.")
            if do == "remind_me":
                row["text"] = " ".join(str(step.get("text") or "").split())[:120]
                if not row["text"]:
                    raise ActionError("Say what the reminder should say.")
            clean.append(row)
        routine["steps"] = clean
        routines = self._all()
        if len(routines) >= MAX_ROUTINES:
            raise ActionError("That's a lot of routines. Remove one first.")
        routines.append(routine)
        self.config.set("routines", routines)
        return f"New routine. {self.describe(routine)}"

    def _find(self, ref: Any) -> dict[str, Any]:
        routines = self._all()
        ref = str(ref or "").strip()
        for routine in routines:
            if routine["id"] == ref:
                return routine
        wanted = ref.lower()
        matches = [r for r in routines if wanted and wanted in self.describe(r).lower()]
        if len(matches) == 1:
            return matches[0]
        raise ActionError("I'm not sure which routine you mean. They're listed in the control panel." if matches else "There's no routine like that.")

    def remove(self, ref: Any) -> str:
        routine = self._find(ref)
        self.config.set("routines", [r for r in self._all() if r["id"] != routine["id"]])
        return f"Removed the routine. ({self.describe(routine)})"

    def switch(self, ref: Any, on: Any) -> str:
        routine = self._find(ref)
        routine["on"], routine["strikes"] = bool(on), 0
        self._store(routine)
        return f"Routine {'on' if on else 'off'}. ({self.describe(routine)})"

    def _store(self, routine: dict[str, Any]) -> None:
        self.config.set("routines", [routine if r["id"] == routine["id"] else r for r in self._all()])

    # ---- running them ------------------------------------------------------------------

    def _matches(self, routine: dict[str, Any], event: dict[str, Any]) -> bool:
        when = routine["when"]
        if TRIGGERS[when][0] != event["name"] or not routine.get("on"):
            return False
        if when == "go_live" and event.get("resumed"):
            return False                  # Producer was restarted mid-stream: you didn't just go live
        if when == "scene_is":
            return event.get("scene") == routine.get("scene") and self.now() - self._own_scene_change > 5
        if when == "dota_win":
            return event.get("result") == "win"
        if when == "dota_loss":
            return event.get("result") == "loss"
        return True

    def _happened(self, event: dict[str, Any]) -> None:
        if self.core.paused:
            return                        # "pause everything" is on
        due = [r for r in self._all() if self._matches(r, event)]
        if due:
            try:
                asyncio.get_running_loop().create_task(self._run_all(due))
            except RuntimeError:
                pass                      # no loop: nothing is running to do it

    async def _run_all(self, due: list[dict[str, Any]]) -> None:
        for routine in due:
            now = self.now()
            self._recent_runs = [t for t in self._recent_runs if now - t < 60]
            if now - self._last_run.get(routine["id"], 0) < COOLDOWN or len(self._recent_runs) >= PER_MINUTE:
                continue
            self._last_run[routine["id"]] = now
            self._recent_runs.append(now)
            await self.run(routine)
        await self.core.notify()

    def _action(self, step: dict[str, Any]) -> dict[str, Any]:
        """Turn one stored step into an action, finding the thing it names as it is right now."""
        do, target, obs, store = step["do"], step.get("target", ""), self.core.obs, self.core.store
        if do == "switch_scene":
            return {"type": "obs.scene", "scene": pick(target, obs.scenes) or target}
        if do in ("show_source", "hide_source"):
            return {"type": "obs.source", "source": pick(target, [s["name"] for s in obs.sources]) or target, "visible": do == "show_source"}
        if do in ("mute", "unmute"):
            names = [a["name"] for a in obs.audio]
            name = obs.microphones[0] if target.lower() in ("mic", "my mic", "microphone") and len(obs.microphones) == 1 else pick(target, names) or target
            return {"type": "obs.mute", "input": name, "muted": do == "mute"}
        if do in ("start_recording", "stop_recording"):
            return {"type": "obs.record", "active": do == "start_recording"}
        if do == "clip":
            return {"type": "obs.clip", "note": "Routine"}
        if do == "remind_me":
            return {"type": "reminder.add", "minutes": step["amount"], "text": step["text"]}
        if do in ("show_widget", "hide_widget"):
            return {"type": "widget.update", "id": store.find(target)["id"], "visible": do == "show_widget"}
        if do == "add_to_counter":
            return {"type": "counter.add", "id": store.find(target, "counter")["id"], "item": 0, "delta": step.get("amount") or 1}
        if do == "reset_counter":
            return {"type": "counter.set", "id": store.find(target, "counter")["id"], "item": 0, "value": 0}
        return {"type": "timer.control", "id": store.find(target, "timer")["id"], "op": "start" if do == "start_timer" else "reset"}

    async def run(self, routine: dict[str, Any]) -> list[str]:
        """Run one routine's steps. Each is checked again here, so nothing outside the list can run."""
        by_you = TRIGGERS[routine["when"]][2]
        done, failed = [], []
        for step in routine["steps"][:MAX_STEPS]:
            try:
                if step.get("do") not in STEPS or (not by_you and not STEPS[step["do"]][1]):
                    raise ActionError("a routine isn't allowed to do that")
                action = self._action(step)
                if action["type"] == "obs.scene":
                    self._own_scene_change = self.now()
                done.append(await self.core.execute(action, automatic=True))
            except ActionError as err:
                failed.append(f"couldn't {self._describe_step(step)} ({str(err).rstrip('.')})")
            except Exception:
                log.warning("A routine step failed", exc_info=True)
                failed.append(f"couldn't {self._describe_step(step)}")
        why = TRIGGERS[routine["when"]][1].format(scene=routine.get("scene") or "").lower()
        said = "; ".join(done + failed) or "Nothing to do"
        self.core.store.add_log(f"{said} (routine: {why})", source="routine")
        routine["runs"] = routine.get("runs", 0) + 1
        if done:
            # The run before this one was left alone, which counts in that routine's favour.
            if self._latest:
                earlier = routine if self._latest[0] == routine["id"] else next((r for r in self._all() if r["id"] == self._latest[0]), None)
                if earlier is not None and earlier.get("strikes"):
                    earlier["strikes"] = 0
                    self._store(earlier)
            self._latest = (routine["id"], self.now())
        self._store(routine)
        return done

    # ---- learning from being undone ------------------------------------------------------

    def _undone(self) -> None:
        """You said undo. If a routine had just run, that counts against it."""
        latest, self._latest = self._latest, None
        if not latest or self.now() - latest[1] > UNDO_WINDOW:
            return
        routine = next((r for r in self._all() if r["id"] == latest[0]), None)
        if routine is None:
            return
        routine["undone"] = routine.get("undone", 0) + 1
        routine["strikes"] = routine.get("strikes", 0) + 1
        if routine["strikes"] >= UNDOS_TO_SWITCH_OFF:
            routine["on"] = False
            self.core.store.add_log(f"Switched off a routine because you undid it {UNDOS_TO_SWITCH_OFF} times running. "
                                    f"It's still in the control panel if you want it back. ({self.describe(routine)})", source="routine")
        self._store(routine)

    def view(self) -> dict[str, Any]:
        return {
            "routines": [{"id": r["id"], "text": self.describe(r), "on": bool(r.get("on")), "runs": r.get("runs", 0), "undone": r.get("undone", 0)}
                         for r in self._all()],
            "triggers": [{"id": key, "text": text.format(scene="a scene…"), "needs_scene": key == "scene_is", "by_you": by_you}
                         for key, (_, text, by_you) in TRIGGERS.items()],
            "steps": [{"id": key, "text": text.format(target="…", amount=1, text="…"), "needs_target": key in NEEDS_TARGET,
                       "needs_amount": key in ("add_to_counter", "remind_me"), "needs_text": key == "remind_me", "display_only_ok": ok}
                      for key, (text, ok) in STEPS.items()],
        }
