"""The one place every action goes through, whatever asked for it.

The control panel uses this now; push-to-talk will use the same path later.
Starting or stopping the stream is never done directly: it waits for a click
on Confirm in the control panel.
"""

from __future__ import annotations

import asyncio
import secrets
import time
from typing import Any, Awaitable, Callable

from .clips import ClipError, Clips
from .obs import ObsClient, ObsError
from .state import ActionError, Store

CONFIRM_SECONDS = 30


def _match(wanted: Any, names: list[str], what: str) -> str:
    """Find a name in OBS ignoring upper/lower case."""
    text = str(wanted or "").strip().lower()
    for name in names:
        if name.lower() == text:
            return name
    raise ActionError(f"OBS has no {what} called “{wanted}”.")


class Core:
    def __init__(self, store: Store, obs: ObsClient) -> None:
        self.store = store
        self.obs = obs
        self.chat: Any = None       # set by the server: live chat, read as data
        self.paused = False         # the panic button: True means "do nothing by yourself"
        self.on_pause: list[Any] = []
        self.routines: Any = None   # set by the server: "when this happens, do that"
        self.after_undo: list[Any] = []
        self.recap: Any = None      # set by the server: the summary of the last stream
        self.recap_draft: Any = None
        self.helpers: Any = None    # set by the server: private warnings, reminders, the pre-stream check
        self.twitch: Any = None     # set by the server: markers, clips and the title, once you've signed in
        self.clips = Clips(obs)     # "clip that" and instant replay; the server tells it where to keep trimmed replays
        self.pending: dict[str, Any] | None = None
        self.broadcast: Callable[[], Awaitable[None]] | None = None
        # Extra sections for the control panel, e.g. {"brain": brain.view}.
        self.panel_extras: dict[str, Callable[[], Any]] = {}
        self._expiry: asyncio.TimerHandle | None = None

    # ---- views --------------------------------------------------------------

    def panel_view(self) -> dict[str, Any]:
        view = self.store.panel_view()
        view["obs"] = self.obs.view()
        pending = self._live_pending()
        view["confirm"] = {"id": pending["id"], "label": pending["label"]} if pending else None
        for name, extra in self.panel_extras.items():
            view[name] = extra()
        return view

    def _live_pending(self) -> dict[str, Any] | None:
        if self.pending and self.pending["expires"] < time.time():
            self.pending = None
        return self.pending

    async def set_paused(self, on: bool) -> str:
        """The panic button. While on, Producer does only what you ask: nothing by itself.

        Switching it on also withdraws anything waiting for an answer (a stream Confirm,
        suggestions), so nothing left over can be clicked by accident afterwards.
        """
        self.paused = on
        if on:
            self.pending = None
        for listener in self.on_pause:
            listener(on)
        await self.notify()
        return ("Paused. Producer will only do what you ask until you resume. Routines, suggestions, watching, trackers, "
                "automatic clips and alerts are all off.") if on else "Resumed. Producer is doing things by itself again."

    async def notify(self) -> None:
        if self.broadcast:
            await self.broadcast()

    # ---- running actions ----------------------------------------------------

    async def run(self, action: Any, source: str = "panel", heard: str | None = None) -> str:
        """Carry out one action, record it in the activity list, and return what happened."""
        did = await self.execute(action)
        self.store.add_log(did, source=source, heard=heard)
        await self.notify()
        return did

    async def execute(self, action: Any, automatic: bool = False) -> str:
        """Carry out one action without recording it (the caller records it).

        `automatic` marks something Producer is doing by itself (a routine, a habit,
        anything learned). Those can never start or stop the stream, or even ask to.
        """
        if not isinstance(action, dict):
            raise ActionError("That request was not understood.")
        kind = str(action.get("type", ""))
        if automatic and (kind in ("obs.stream", "undo", "twitch.title", "twitch.clip", "recap.draft", "widget.remove", "pause.set") or kind.startswith("routine.")):
            raise ActionError("Producer never does that by itself.")
        if automatic and kind == "obs.clip":
            action = {**action, "clip_only": True}      # by itself, a clip is a saved file and nothing more: no Twitch marker
        try:
            if kind == "undo":
                did = await self._undo()
                for listener in self.after_undo:
                    listener()
                return did
            if kind == "pause.set":
                return await self.set_paused(bool(action.get("on", True)))
            if kind == "theme.set":
                return self.store.set_theme(action.get("preset"), action.get("accent"), action.get("second"))
            if kind == "ticker.show":
                # One market ticker: made the first time, its symbols changed after that.
                existing = next((w for w in self.store.widgets.values() if w["kind"] == "ticker"), None)
                if existing is None:
                    return self.store.apply({"type": "widget.create", "kind": "ticker", "title": "Market ticker",
                                             "symbols": action.get("symbols"), "slot": action.get("slot")})
                return self.store.apply({"type": "widget.update", "id": existing["id"], "symbols": action.get("symbols"),
                                         "slot": action.get("slot"), "visible": True})
            if kind.startswith("routine."):
                # Making, removing or switching a routine. Only ever from your own request or the control panel.
                if self.routines is None:
                    raise ActionError("That isn't available right now.")
                if kind == "routine.create":
                    return self.routines.create(action.get("when"), action.get("steps"), action.get("scene"))
                if kind == "routine.remove":
                    return self.routines.remove(action.get("id"))
                if kind == "routine.switch":
                    return self.routines.switch(action.get("id"), action.get("on"))
                raise ActionError("That request was not understood.")
            if kind.startswith("obs."):
                return await self._obs(action, remember=True)
            if kind in ("recap.show", "recap.draft"):
                if self.recap is None:
                    raise ActionError("That isn't available right now.")
                return self.recap.show() if kind == "recap.show" else await self.recap_draft()
            if kind in ("reminder.add", "reminder.cancel", "check.stream"):
                if self.helpers is None:
                    raise ActionError("That isn't available right now.")
                if kind == "reminder.add":
                    return self.helpers.remind(action.get("minutes"), action.get("text"))
                if kind == "reminder.cancel":
                    return self.helpers.forget_reminder(action.get("text"))
                return self.helpers.pre_stream_check()
            if kind.startswith("twitch."):
                # Things on your Twitch channel itself. Only ever because you asked.
                if self.twitch is None:
                    raise ActionError("Twitch isn't set up yet.")
                if kind == "twitch.marker":
                    return await self.twitch.marker(action.get("note") or "")
                if kind == "twitch.clip":
                    return await self.twitch.clip()
                if kind == "twitch.title":
                    return await self.twitch.set_title(action.get("title"), action.get("game"))
                raise ActionError("That request was not understood.")
            if kind in ("chat.feature", "chat.unfeature"):
                # Showing one chat message on stream. Only a request from the streamer reaches here;
                # the message is found by the name they said, never chosen by chat itself.
                if self.chat is None:
                    raise ActionError("Chat isn't being read yet. Type your Twitch channel name in the Chat section.")
                if kind == "chat.unfeature":
                    return self.chat.unfeature()
                return self.chat.feature(action.get("who"), action.get("words"), action.get("id"))
            return self.store.apply(action)
        except ObsError as err:
            raise ActionError(str(err)) from None

    async def _undo(self) -> str:
        entry = self.store.pop_undo()
        if "widgets" in entry:
            if "theme" in entry:
                self.store.theme = entry["theme"] or None
            self.store.restore(entry["widgets"], entry.get("design"))
        else:
            try:
                await self._obs(entry["obs"], remember=False)
            except (ActionError, ObsError):
                self.store.push_undo(entry)
                raise
        return f"Undid: {entry['label']}"

    async def _obs(self, action: dict[str, Any], remember: bool) -> str:
        kind = action["type"]
        obs = self.obs
        if kind == "obs.stream":
            return self._ask_to_confirm(bool(action.get("active")))
        if not obs.connected:
            raise ActionError("OBS is not connected.")
        if kind in ("obs.clip", "obs.replay", "obs.replay_stop", "obs.replay_buffer"):
            # Clips and replays. A saved file can't be un-saved, so these are not added to Undo
            # (a replay that is showing is stopped with "stop the replay").
            try:
                if kind == "obs.clip":
                    did = await self.clips.clip(action.get("note") or "")
                    if self.twitch is not None and self.twitch.signed_in() and obs.streaming and not did.startswith("Already") and not action.get("clip_only"):
                        try:
                            # The same moment, marked in your Twitch broadcast too, so it is easy to find afterwards.
                            await self.twitch.marker(action.get("note") or "Clip")
                            did += ", and marked it on Twitch"
                        except ActionError:
                            pass
                    return did
                if kind == "obs.replay":
                    return await self.clips.replay(action.get("seconds"), bool(action.get("slow")))
                if kind == "obs.replay_stop":
                    return await self.clips.stop_replay()
                return await self.clips.set_buffer(bool(action.get("active")))
            except ClipError as err:
                raise ActionError(str(err)) from None

        if kind == "obs.scene":
            scene = _match(action.get("scene"), obs.scenes, "scene")
            previous = obs.current_scene
            if scene == previous:
                raise ActionError(f"Already on {scene}.")
            await obs.set_scene(scene)
            did, inverse = f"Switched to scene {scene}", {"type": "obs.scene", "scene": previous}

        elif kind == "obs.source":
            name = _match(action.get("source"), [s["name"] for s in obs.sources], "source in this scene")
            source = next(s for s in obs.sources if s["name"] == name)
            visible = bool(action.get("visible"))
            await obs.set_source_visible(source["id"], visible)
            did = f"{'Showed' if visible else 'Hid'} source {name}"
            inverse = {"type": "obs.source", "source": name, "visible": not visible}

        elif kind == "obs.mute":
            name = _match(action.get("input"), [a["name"] for a in obs.audio], "audio input")
            muted = bool(action.get("muted"))
            await obs.set_muted(name, muted)
            did = f"{'Muted' if muted else 'Unmuted'} {name}"
            inverse = {"type": "obs.mute", "input": name, "muted": not muted}

        elif kind == "obs.record":
            active = bool(action.get("active"))
            if active == obs.recording:
                raise ActionError("Already recording." if active else "Not recording.")
            await obs.set_recording(active)
            did = "Started recording" if active else "Stopped recording"
            inverse = {"type": "obs.record", "active": not active}

        else:
            raise ActionError("That request was not understood.")

        if remember:
            self.store.push_undo({"label": did, "obs": inverse})
        return did

    # ---- stream start/stop needs a click ------------------------------------

    def _ask_to_confirm(self, active: bool) -> str:
        if not self.obs.connected:
            raise ActionError("OBS is not connected.")
        if active == self.obs.streaming:
            raise ActionError("Already streaming." if active else "Not streaming.")
        label = "Start streaming" if active else "Stop streaming"
        self.pending = {
            "id": secrets.token_urlsafe(8),
            "label": label,
            "active": active,
            "expires": time.time() + CONFIRM_SECONDS,
        }
        if self._expiry:
            self._expiry.cancel()
        loop = asyncio.get_running_loop()
        self._expiry = loop.call_later(
            CONFIRM_SECONDS + 0.5, lambda: loop.create_task(self.notify())
        )
        return f"Waiting for you to confirm: {label}"

    async def confirm(self, confirm_id: Any, accept: bool) -> str:
        """Only the control panel calls this. Voice and chat never can."""
        pending = self._live_pending()
        if not pending or pending["id"] != confirm_id:
            raise ActionError("That request has expired. Ask again.")
        self.pending = None
        if accept:
            try:
                await self.obs.set_streaming(pending["active"])
            except ObsError as err:
                await self.notify()
                raise ActionError(str(err)) from None
            did = "Started streaming" if pending["active"] else "Stopped streaming"
        else:
            did = f"Cancelled: {pending['label']}"
        self.store.add_log(did, source="panel")
        await self.notify()
        return did
