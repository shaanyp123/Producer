"""Private warnings, worked out on this PC from what OBS already knows. No Claude, no cost.

- You're talking while your microphone is muted in OBS.
- The stream is dropping frames, and which of three causes it is.
- OBS has lost its connection to the streaming service.
- The recording drive is nearly full.
- The stream is showing a black picture.

Everything here is text in the control panel and a line in the Activity list.
Nothing is shown on stream, nothing makes a sound, and nothing is changed in
OBS: these only tell you. They run only while you are streaming or recording.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from typing import Any, Callable

from .config import Config
from .core import Core
from .events import Events
from .picture import read_png

log = logging.getLogger("producer.helpers")

CHECK_SECONDS = 2
# Talking while muted
SPEECH_LEVEL = 0.003          # about -50 dB: quieter than this is room noise, not speech
TALK_WINDOW = 1.5             # seconds looked back over
TALK_SHARE = 0.5              # at least this share of that time was above the speech level
MUTED_CLEAR = 6               # seconds of quiet (or unmuting) before the warning goes away
# Lost frames
HEALTH_WINDOW = 10            # seconds
LOSS_WARN = 0.01              # more than 1 frame in 100 lost within the window
LOSS_CLEAR = 0.002
HEALTH_CLEAR = 20             # seconds of being fine before the warning goes away
LOW_DISK_MB = 2000
# Black picture
BLACK_MEAN, BLACK_MAX = 12, 45   # out of 255: the whole small copy is this dark
BLACK_CHECKS = 2                 # this many checks in a row (4 seconds)

SNOOZE_SECONDS = 10 * 60

KINDS = {
    "muted": "You're talking while muted",
    "health": "Stream health",
    "picture": "Black picture",
}

FIXES = {
    "not_sent": ("Your internet isn't keeping up: {pct} of frames were dropped in the last ten seconds.",
                 "Lower the video bitrate in OBS (Settings → Output), or check nothing else is using your upload."),
    "not_encoded": ("The video encoder is overloaded: {pct} of frames were skipped in the last ten seconds.",
                    "The game and OBS are sharing the graphics card. Lower the stream's output resolution or frame rate "
                    "(Settings → Video), or cap the game's frame rate."),
    "not_drawn": ("OBS is struggling to draw the picture: {pct} of frames lagged in the last ten seconds.",
                  "The game is leaving OBS too little of the graphics card. Cap the game's frame rate, or run OBS as administrator."),
}


class Helpers:
    def __init__(self, core: Core, config: Config, events: Events | None = None,
                 now: Callable[[], float] = time.time) -> None:
        self.core = core
        self.config = config
        self.events = events or Events()
        self.now = now
        self.alerts: dict[str, dict[str, Any]] = {}       # id -> kind, text, fix, since
        self._snoozed: dict[str, float] = {}              # id -> until when
        self._loud: deque[tuple[float, bool]] = deque()   # recent moments: was the muted mic picking up speech?
        self._quiet_since = 0.0
        self._health: deque[tuple[float, dict[str, Any]]] = deque()
        self._fine_since: dict[str, float] = {}
        self._black = 0
        self._was: dict[str, Any] = {}
        core.obs.on_levels = self.levels

    # ---- switches ------------------------------------------------------------

    def on(self, kind: str) -> bool:
        return bool((self.config["warnings"] or {}).get(kind, True))

    def quiet_here(self, kind: str) -> bool:
        return self.core.obs.current_scene in ((self.config["warnings_quiet"] or {}).get(kind) or [])

    def set_on(self, kind: str, on: bool) -> None:
        self.config.set("warnings", {**(self.config["warnings"] or {}), kind: bool(on)})
        if not on:
            for key in [k for k, a in self.alerts.items() if a["kind"] == kind]:
                del self.alerts[key]

    def never_on_this_scene(self, alert_id: str) -> None:
        alert = self.alerts.pop(alert_id, None)
        scene = self.core.obs.current_scene
        if alert and scene:
            quiet = dict(self.config["warnings_quiet"] or {})
            quiet[alert["kind"]] = sorted({*quiet.get(alert["kind"], []), scene})
            self.config.set("warnings_quiet", quiet)

    def snooze(self, alert_id: str) -> None:
        if self.alerts.pop(alert_id, None):
            self._snoozed[alert_id] = self.now() + SNOOZE_SECONDS

    def live(self) -> bool:
        obs = self.core.obs
        return obs.connected and (obs.streaming or obs.recording)

    # ---- raising and clearing -------------------------------------------------

    def _raise(self, alert_id: str, kind: str, text: str, fix: str = "") -> bool:
        if not self.on(kind) or self.quiet_here(kind) or self._snoozed.get(alert_id, 0) > self.now():
            return False
        known = self.alerts.get(alert_id)
        if known:
            known.update(text=text, fix=fix)
            return False
        self.alerts[alert_id] = {"id": alert_id, "kind": kind, "text": text, "fix": fix, "since": self.now()}
        self.core.store.add_log(f"⚠ {text}", source="helper")
        self.events.announce("warning.up", id=alert_id, text=text)
        return True

    def _clear(self, alert_id: str) -> bool:
        if self.alerts.pop(alert_id, None):
            self.events.announce("warning.cleared", id=alert_id)
            return True
        return False

    def _changed(self) -> None:
        try:
            asyncio.get_running_loop().create_task(self.core.notify())
        except RuntimeError:
            pass

    # ---- talking while muted ---------------------------------------------------

    def levels(self, levels: dict[str, float]) -> None:
        """Called many times a second with how loud each OBS input is, before the fader and the mute."""
        obs = self.core.obs
        now = self.now()
        muted = [a["name"] for a in obs.audio if a["muted"] and a["name"] in obs.microphones]
        if not muted or not self.live():
            self._loud.clear()
            if self._clear("muted"):
                self._changed()
            return
        speaking = max(levels.get(name, 0.0) for name in muted) >= SPEECH_LEVEL
        self._loud.append((now, speaking))
        while self._loud and now - self._loud[0][0] > TALK_WINDOW:
            self._loud.popleft()
        if speaking:
            self._quiet_since = 0.0
        elif not self._quiet_since:
            self._quiet_since = now
        covered = now - self._loud[0][0]
        share = sum(1 for _, was in self._loud if was) / len(self._loud)
        if covered >= TALK_WINDOW * 0.8 and share >= TALK_SHARE:
            names = " and ".join(muted[:2])
            if self._raise("muted", "muted", f"You're talking, but {names} is muted in OBS.",
                           "Unmute it in OBS, or say “unmute the mic”. If you mean to be muted, ignore this."):
                self._changed()
        elif self._quiet_since and now - self._quiet_since >= MUTED_CLEAR and self._clear("muted"):
            self._changed()

    # ---- the regular check -----------------------------------------------------

    async def run(self) -> None:
        while True:
            await asyncio.sleep(CHECK_SECONDS)
            try:
                await self.check()
            except Exception:
                log.warning("A check failed", exc_info=True)

    async def check(self) -> None:
        obs = self.core.obs
        changed = self._notice_changes()
        if not self.live():
            self._health.clear()
            self._black = 0
            for key in [k for k, a in self.alerts.items() if a["kind"] in ("health", "picture")]:
                changed |= self._clear(key)
            if changed:
                await self.core.notify()
            return
        if self.on("health"):
            changed |= self._judge_health(await obs.health())
        if self.on("picture"):
            changed |= await self._judge_picture()
        if changed:
            await self.core.notify()

    def _notice_changes(self) -> bool:
        """Announce the stream starting and stopping, recording, and scene changes, for anything that listens."""
        obs = self.core.obs
        now = {"streaming": obs.connected and obs.streaming, "recording": obs.connected and obs.recording,
               "scene": obs.current_scene if obs.connected else None}
        before, self._was = self._was, now
        if not before:
            return False
        if now["streaming"] != before["streaming"]:
            self.events.announce("stream.started" if now["streaming"] else "stream.stopped")
        if now["recording"] != before["recording"]:
            self.events.announce("recording.started" if now["recording"] else "recording.stopped")
        if now["scene"] != before["scene"] and now["scene"]:
            self.events.announce("scene.changed", scene=now["scene"], before=before["scene"])
        # A scene the warning was told to stay quiet on: take down anything that is showing.
        cleared = False
        for key in [k for k, a in self.alerts.items() if self.quiet_here(a["kind"])]:
            cleared |= self._clear(key)
        return cleared

    def _judge_health(self, sample: dict[str, Any] | None) -> bool:
        if sample is None:
            return False
        now = self.now()
        changed = False
        if sample["reconnecting"]:
            changed |= self._raise("reconnecting", "health", "OBS has lost its connection to the streaming service and is trying again.",
                                   "Check your internet. OBS keeps trying by itself; your viewers see a frozen or missing stream meanwhile.")
        else:
            changed |= self._clear("reconnecting")
        disk = sample.get("disk_mb")
        if self.core.obs.recording and isinstance(disk, (int, float)) and 0 < disk < LOW_DISK_MB:
            changed |= self._raise("disk", "health", f"The drive you record to has only {disk / 1000:.1f} GB left.",
                                   "Free some space or stop recording before it fills up.")
        else:
            changed |= self._clear("disk")

        if self._health and any(self._went_backwards(self._health[-1][1], sample, part) for part in FIXES):
            self._health.clear()          # OBS started its counts again (a new stream): start again too
        self._health.append((now, sample))
        while len(self._health) > 2 and now - self._health[1][0] >= HEALTH_WINDOW:
            self._health.popleft()
        oldest_at, oldest = self._health[0]
        if now - oldest_at < HEALTH_WINDOW * 0.6:
            return changed                # the first few checks only set the starting point
        totals = {"not_sent": "sent", "not_encoded": "encoded", "not_drawn": "drawn"}
        for lost, total in totals.items():
            if not all(isinstance(s.get(k), (int, float)) for s in (oldest, sample) for k in (lost, total)):
                continue
            frames = sample[total] - oldest[total]
            share = (sample[lost] - oldest[lost]) / frames if frames > 0 else 0.0
            if share > LOSS_WARN:
                text, fix = FIXES[lost]
                changed |= self._raise(lost, "health", text.format(pct=f"{share:.0%}" if share >= 0.1 else f"{share:.1%}"), fix)
                self._fine_since.pop(lost, None)
            elif lost in self.alerts and share < LOSS_CLEAR:
                self._fine_since.setdefault(lost, now)
                if now - self._fine_since[lost] >= HEALTH_CLEAR:
                    changed |= self._clear(lost)
                    self._fine_since.pop(lost, None)
        return changed

    @staticmethod
    def _went_backwards(before: dict[str, Any], after: dict[str, Any], part: str) -> bool:
        a, b = before.get(part), after.get(part)
        return isinstance(a, (int, float)) and isinstance(b, (int, float)) and b < a

    async def _judge_picture(self) -> bool:
        tiny = await self.core.obs.thumbnail(64)
        picture = await asyncio.to_thread(read_png, tiny) if tiny else None
        if picture is None:
            return False                  # couldn't tell: say nothing
        grey = picture.grey
        black = sum(grey) / len(grey) < BLACK_MEAN and max(grey) < BLACK_MAX
        self._black = self._black + 1 if black else 0
        if self._black >= BLACK_CHECKS:
            return self._raise("black", "picture", f"Your stream is showing a black picture on “{self.core.obs.current_scene}”.",
                               "Check the game or window capture in OBS. If this scene is meant to be black, choose “Never on this scene”.")
        return self._clear("black") if not black else False

    # ---- what the control panel shows ------------------------------------------

    def view(self) -> dict[str, Any]:
        return {
            "alerts": sorted(self.alerts.values(), key=lambda a: a["since"]),
            "kinds": [{"id": kind, "name": name, "on": self.on(kind)} for kind, name in KINDS.items()],
            "quiet": {kind: list(scenes) for kind, scenes in (self.config["warnings_quiet"] or {}).items() if scenes},
        }
