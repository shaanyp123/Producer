"""Local web server: the overlay page for OBS and the private control panel.

It listens on 127.0.0.1 only, so nothing outside this PC can reach it, and it
refuses requests that come from other websites open in a browser.
"""

from __future__ import annotations

import asyncio
import json
import hashlib
import html
import os
import re
from contextlib import asynccontextmanager
import logging
import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .autonomy import Autonomy, AutonomyError
from .brain import FAST_MODEL, MAX_NOTES, Brain
from .config import Config
from .core import Core
from .costs import Costs
from .discord_bot import DiscordBot
from .learner import BEHAVIOUR, Learner
from .memory import KINDS, Memory, MemoryError
from .settings import save_env_value
from .state import ActionError
from .updater import CONFIRM_AFTER, UpdateError, Updater, write_known_good
from . import diagnostics, logs
from .chat import Chat, read_twitch
from .restream import Restream
from .routines import Routines
from .selftest import SelfTest
from .shortcuts import Shortcuts
from .twitch import Twitch
from .dota import Dota
from .events import Events
from .helpers import KINDS as WARNING_KINDS, Helpers
from .privacy import RULES, Privacy
from .recap import Recap, clock as recap_clock
from .vision import INTERVALS, MODES, Watcher
from .voice import Voice

# Things speech-to-text tends to "hear" in silence. Treated as nothing said.
NOT_SPEECH = {"", "you", "thank you", "thanks", "thanks for watching", "bye", "okay", "ok"}

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def page_build() -> str:
    """Changes whenever the overlay or panel files change (that is, after an update)."""
    digest = hashlib.sha256()
    for path in sorted(WEB_DIR.glob("*")):
        if path.is_file():
            digest.update(path.name.encode() + path.read_bytes())
    return digest.hexdigest()[:12]


class Hub:
    """Keeps track of open overlay and panel pages and pushes updates to them."""

    def __init__(self, core: Core) -> None:
        self.core = core
        self.voice: Voice | None = None
        self.discord: DiscordBot | None = None
        self.build = page_build()
        self.overlays: set[WebSocket] = set()
        self.panels: set[WebSocket] = set()

    async def _send_all(self, sockets: set[WebSocket], payload: dict[str, Any]) -> None:
        for ws in list(sockets):
            try:
                await ws.send_json(payload)
            except Exception:
                sockets.discard(ws)

    async def send_voices(self) -> None:
        """Who is talking right now. Small and frequent, so it has its own message."""
        if self.discord is not None:
            payload = self.discord.voices_view()
            await self._send_all(self.overlays, payload)
            await self._send_all(self.panels, payload)

    async def broadcast(self) -> None:
        if self.voice is not None:
            # Background listening is on only while a tracker exists and the switch is on.
            self.voice.background_on = bool(
                self.voice.config["always_listen"] and self.core.store.watched()
            )
        await self._send_all(self.overlays, {**self.core.store.overlay_view(), "build": self.build})
        await self._send_all(self.panels, self.core.panel_view())


def create_app(
    core: Core,
    port: int,
    env_path: Path | None = None,
    config: Config | None = None,
    use_voice: bool = True,
    updater: Updater | None = None,
) -> FastAPI:
    store = core.store
    hub = Hub(core)
    core.broadcast = hub.broadcast
    core.obs.on_change = hub.broadcast
    config = config or Config()
    brain = Brain(core)
    core.panel_extras["brain"] = brain.view

    # What Producer learns, how much it may do by itself, and what it spends. All kept in data/ on this PC.
    data_dir = config.path.parent if config.path else None
    memory = Memory(data_dir / "memory.json" if data_dir else None)
    costs = Costs(data_dir / "costs.json" if data_dir else None)
    autonomy = Autonomy(data_dir / "autonomy.json" if data_dir else None)
    learner = Learner(memory, autonomy, costs, data_dir / "journal.json" if data_dir else None)
    brain.memory, brain.costs = memory, costs
    brain.after_request = learner.maybe_reflect
    store.on_log = learner.on_log
    autonomy.log = lambda did: store.add_log(did, source="auto")
    autonomy.notify = hub.broadcast
    learner.client = lambda: brain.client
    learner.count = lambda response: brain._count(response, "learning")
    learner.log = lambda did: store.add_log(did, source="learning")
    learner.context = lambda: ", ".join(core.obs.scenes + [w["title"] for w in store.widgets.values()])

    def memory_view() -> dict[str, Any]:
        view = memory.view()
        fresh = [i["text"] for i in view["items"] if i["status"] == "active" and i["at"] > memory.seen_at]
        by_itself = [b["name"] for b in autonomy.view()["behaviours"] if b["level"] in ("tell", "silent")]
        return {**view, "learner": learner.view(), "summary": {"fresh": fresh[:8], "by_itself": by_itself}}

    core.panel_extras["memory"] = memory_view
    core.panel_extras["autonomy"] = autonomy.view
    core.panel_extras["costs"] = costs.view

    was_live = {"on": False}

    async def obs_changed() -> None:
        await hub.broadcast()
        live = bool(core.obs.connected and core.obs.streaming)
        if live != was_live["on"]:
            was_live["on"] = live
            # Noting when streams start and end, and a look at what can be learned once one ends.
            asyncio.create_task(learner.stream_changed(live))

    core.obs.on_change = obs_changed
    core.panel_extras["build"] = lambda: hub.build

    async def heard(text: str) -> None:
        """Something was said while the talk key was held."""
        if text.lower().strip(" .!?,") in NOT_SPEECH:
            store.add_log("Didn't catch that. Hold the key, speak, then let go.", source="voice")
            await hub.broadcast()
            return
        # What it is known to mishear is put right here, on this PC, before anything acts on the words.
        await brain.handle(memory.fix_speech(text), source="voice")

    async def key_action(action: dict[str, Any]) -> None:
        """A counter key was pressed. Works with no internet."""
        try:
            await core.run(action, source="hotkey")
        except ActionError:
            pass

    def speech_hints() -> str:
        # Names the speech-to-text should expect: scenes, widgets, and words from the streamer's notes.
        names = core.obs.scenes + [w["title"] for w in store.widgets.values()]
        notes = re.sub(r"\s+", " ", str(config["notes"]))[:300] if config else ""
        names += memory.speech_words()  # the right spellings of words it has misheard before
        return "Stream producer commands. " + ", ".join(names[:45]) + (". " + notes if notes else "")

    config = config or Config()
    async def overheard(text: str) -> None:
        await brain.overheard(memory.fix_speech(text))

    voice = Voice(config, heard, key_action, hub.broadcast, speech_hints, overheard)
    hub.voice = voice
    core.panel_extras["voice"] = voice.view
    brain.needs_approval = lambda: bool(config["approve_new_widgets"])
    brain.notes = lambda: str(config["notes"])
    brain.smart = lambda: config["brain_model"] == "smart"

    def add_note(text: str) -> None:
        config.set("notes", (str(config["notes"]).rstrip() + "\n" + text).strip()[-MAX_NOTES:])

    brain.add_note = add_note
    core.panel_extras["options"] = lambda: {
        "approve_new_widgets": bool(config["approve_new_widgets"]),
        "brain_model": config["brain_model"],
        "quick_commands": bool(config["quick_commands"]),
        "notes": str(config["notes"]),
    }

    events = Events()
    helpers = Helpers(core, config, events)
    core.helpers = helpers
    helpers.overlay_count = lambda: len(hub.overlays)
    helpers.overlay_address = f":{port}/overlay"
    helpers.extra_checks += [
        lambda: ("The overlay page is open in OBS", "yes" if hub.overlays else "no",
                 "" if hub.overlays else "OBS hasn't loaded the overlay. Check the Browser source's address ends in /overlay."),
        lambda: ("Producer can take requests", "yes" if brain.client is not None else "no",
                 "" if brain.client is not None else "Add your Anthropic API key in the control panel."),
    ]
    core.panel_extras["helpers"] = helpers.view
    routines = Routines(core, config, events)
    core.routines = routines
    core.panel_extras["routines"] = routines.view
    recap = Recap(core, events, data_dir / "recaps" if data_dir else None)
    core.recap = recap
    brain.quick = lambda: bool(config["quick_commands"])
    brain.shortcuts = Shortcuts(config)
    core.after_undo.append(brain.shortcuts.undone)
    core.panel_extras["shortcuts"] = brain.shortcuts.view
    # The panic button. Kept in the settings, so it is still on after a restart until you resume.
    core.paused = bool(config["paused"])
    costs.paused = lambda: core.paused
    autonomy.paused = lambda: core.paused
    autonomy.hold = lambda: dota.in_the_action

    def paused_changed(on: bool) -> None:
        config.set("paused", bool(on))
        if on:
            autonomy.suggestions.clear()
    core.on_pause.append(paused_changed)
    core.panel_extras["paused"] = lambda: core.paused
    core.recap_draft = lambda: recap.draft(brain.client, brain._count, FAST_MODEL)
    core.panel_extras["recap"] = recap.view
    chat = Chat(core, config, events)
    core.chat = chat
    restream = Restream(chat, env_path, port)
    twitch = Twitch(chat, config, env_path)
    core.twitch = twitch
    core.panel_extras["chat"] = lambda: {**chat.view(), "restream": restream.view(), "twitch": twitch.view()}
    dota = Dota(core, config, events, autonomy, port)
    core.panel_extras["dota"] = dota.view
    privacy = Privacy(core, config)
    watcher = Watcher(core, brain, config, privacy)
    core.panel_extras["privacy"] = privacy.view
    brain.look = watcher.look
    brain.screen_note = watcher.screen_note
    core.panel_extras["vision"] = watcher.view

    async def soundboard_clip() -> None:
        """A bot played a clip in the call. It can add one to soundboard counters and nothing else."""
        done = []
        for widget_id in store.fed_by("soundboard"):
            try:
                done.append(await core.execute({"type": "counter.add", "id": widget_id, "item": 0, "delta": 1}))
            except ActionError:
                pass
        if done:
            store.add_log("; ".join(done), source="discord")
            await hub.broadcast()

    discord = DiscordBot(config, WEB_DIR.parent / "discord", hub.broadcast, hub.send_voices, soundboard_clip)
    hub.discord = discord
    recap.extras += [
        lambda: {"talk_time": {p["name"]: recap_clock(p["seconds"]) for p in discord.voices_view()["people"] if p["seconds"] >= 60}},
        lambda: {"spent": costs.view()["session_total"]},
    ]
    # Speech in the call, turned into text on this PC when that is switched on. It goes to the
    # trackers and nowhere else: nothing said in Discord, by anyone, is ever a command.
    discord.to_text = voice.transcribe_other
    discord.on_said = brain.heard_in_call
    discord.wait_for = lambda: voice.state != "idle"
    core.panel_extras["discord"] = discord.view
    if updater is not None:
        updater.on_change = hub.broadcast
        core.panel_extras["update"] = updater.view

    async def check_for_update() -> None:
        await asyncio.sleep(5)
        await updater.check(quiet=True)
        if updater.undone:
            store.add_log("The last update didn't start properly, so the previous version was put back. Nothing of yours was lost.", source="system")
            await hub.broadcast()
        # Still running after this long: the version works on this PC. Stop watching the update,
        # and note the exact parts installed so later updates leave them as they are.
        await asyncio.sleep(max(0.0, CONFIRM_AFTER - 5))
        updater.confirm_working()
        try:
            await asyncio.to_thread(write_known_good, Path(sys.prefix))
        except Exception:
            logging.getLogger("producer.update").warning("Couldn't note the installed parts", exc_info=True)

    async def show_held_suggestions() -> None:
        # A suggestion held back during a fight appears as soon as there is a quiet moment.
        held = 0
        while True:
            await asyncio.sleep(2)
            now = autonomy.view()["held"]
            if now != held:
                held = now
                await hub.broadcast()

    async def learn_from_last_time() -> None:
        # Producer is usually stopped by closing its window, so anything not yet looked at is read at the next start.
        await asyncio.sleep(20)
        await learner.reflect()

    selftest = SelfTest(core, Path(__file__).resolve().parents[1], port,
                        {"overlays": lambda: len(hub.overlays), "chat": chat, "dota": dota, "voice": voice, "brain": brain, "updater": updater},
                        lambda practice: Brain(practice))
    core.panel_extras["selftest"] = selftest.view

    app_state = {"selftest": selftest, "chat": chat, "restream": restream, "twitch": twitch, "brain": brain, "voice": voice, "discord": discord, "watcher": watcher, "helpers": helpers, "events": events, "dota": dota,
                 "memory": memory, "autonomy": autonomy, "costs": costs, "learner": learner}

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        tasks = [asyncio.create_task(core.obs.run()), asyncio.create_task(helpers.run()), asyncio.create_task(show_held_suggestions())]
        if use_voice:
            tasks.append(asyncio.create_task(voice.start()))
            tasks.append(asyncio.create_task(read_twitch(chat, lambda: str(config["twitch_channel"] or ""))))
            tasks.append(asyncio.create_task(restream.run()))
            tasks.append(asyncio.create_task(twitch.run()))
        if updater is not None:
            tasks.append(asyncio.create_task(check_for_update()))
        if use_voice:
            tasks.append(asyncio.create_task(watcher.run()))
            tasks.append(asyncio.create_task(learn_from_last_time()))
            await discord.start()
        yield
        discord.stop()
        for task in tasks:
            task.cancel()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.parts = app_state
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://{host}" for host in allowed_hosts}

    def is_local(headers, must_say_where_from: bool = False) -> bool:
        """True only for our own pages, not for other websites or other machines.

        Opening a page (typing the address, an OBS source or dock) carries no
        "Origin", so that alone is allowed. Anything that can change something
        or stays connected must say it comes from one of our own pages. A
        browser always fills that in and a web page cannot fake it.
        """
        if headers.get("host") not in allowed_hosts:
            return False
        origin = headers.get("origin")
        if origin is None:
            return not must_say_where_from
        return origin in allowed_origins

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        changes_something = request.method not in ("GET", "HEAD")
        if request.url.path == "/gsi/dota" and request.method == "POST":
            # The game is not a web page, so it sends no "Origin" (a web page always does, and is refused
            # here). It must be on this PC and carry the token from the file Producer wrote for it.
            if request.headers.get("host") not in allowed_hosts or request.headers.get("origin") is not None:
                return JSONResponse({"error": "Not allowed."}, status_code=403)
            return await call_next(request)
        if not is_local(request.headers, must_say_where_from=changes_something):
            return JSONResponse({"error": "Not allowed."}, status_code=403)
        if changes_something and not request.headers.get("content-type", "").lower().startswith("application/json"):
            # Our pages always send JSON. A form on another website cannot.
            return JSONResponse({"error": "Not allowed."}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        # No frame on our pages may load an address. A custom widget is written
        # straight into its frame, so it still shows, but it cannot send itself
        # (and its data) to a website. And none of our pages may be shown inside
        # another page, so nothing can trick a click on the control panel.
        # The one exception: the overlay may frame the market ticker's own local page
        # (see ticker.py), which is a different address and so a different website to the browser.
        frames = f"http://127.0.0.1:{port + 1}" if request.url.path == "/overlay" else "'none'"
        response.headers["Content-Security-Policy"] = f"frame-src {frames}; frame-ancestors 'none'; object-src 'none'"
        return response

    @app.get("/")
    async def root():
        return RedirectResponse("/panel")

    @app.get("/overlay")
    async def overlay():
        return FileResponse(WEB_DIR / "overlay.html")

    @app.get("/panel")
    async def panel():
        return FileResponse(WEB_DIR / "panel.html")

    async def read_json(request: Request) -> dict[str, Any]:
        try:
            body = await request.json()
        except Exception:
            body = None
        if not isinstance(body, dict):
            raise ActionError("That request was not understood.")
        return body

    def refused(err: Exception) -> JSONResponse:
        return JSONResponse({"error": str(err)}, status_code=400)

    @app.post("/api/action")
    async def action(request: Request):
        try:
            return {"did": await core.run(await read_json(request), source="panel")}
        except ActionError as err:
            return refused(err)

    @app.post("/api/confirm")
    async def confirm(request: Request):
        """Stream start/stop. Only this page-click route can approve it."""
        try:
            body = await read_json(request)
            return {"did": await core.confirm(body.get("id"), bool(body.get("accept")))}
        except ActionError as err:
            return refused(err)

    @app.post("/api/obs-password")
    async def obs_password(request: Request):
        try:
            password = (await read_json(request)).get("password")
            if not isinstance(password, str) or not password or len(password) > 200:
                raise ActionError("Enter the password from OBS.")
            if env_path:
                save_env_value(env_path, "OBS_WEBSOCKET_PASSWORD", password)
            core.obs.set_password(password)
            return {"did": "Saved."}
        except (ActionError, ValueError) as err:
            return refused(err)

    @app.post("/api/say")
    async def say(request: Request):
        """The typed backup for push-to-talk."""
        try:
            text = (await read_json(request)).get("text")
            if not isinstance(text, str) or not text.strip():
                raise ActionError("Type a request first.")
            return {"did": await brain.handle(text, source="typed")}
        except ActionError as err:
            return refused(err)

    @app.post("/api/api-key")
    async def api_key(request: Request):
        try:
            key = (await read_json(request)).get("key")
            if not isinstance(key, str) or len(key.strip()) < 20 or len(key) > 300 or " " in key.strip():
                raise ActionError("That doesn't look like an Anthropic API key.")
            if env_path:
                save_env_value(env_path, "ANTHROPIC_API_KEY", key.strip())
            brain.set_key(key)
            await hub.broadcast()
            return {"did": "Saved."}
        except (ActionError, ValueError) as err:
            return refused(err)

    @app.post("/api/voice")
    async def voice_settings(request: Request):
        try:
            body = await read_json(request)
            op = body.get("op")
            if op == "set_talk_key":
                voice.begin_capture("talk")
            elif op == "set_counter_key":
                widget = store.find(body.get("id"), "counter")
                item = body.get("item")
                if not isinstance(item, int) or not 0 <= item < len(widget["items"]):
                    raise ActionError("That counter part does not exist.")
                delta = -1 if body.get("delta") == -1 else 1
                voice.begin_capture("counter", {"id": widget["id"], "item": item, "delta": delta})
            elif op == "cancel":
                voice.cancel_capture()
            elif op == "talk_mode" and body.get("mode") in ("hold", "tap"):
                voice.config.set("talk_mode", body["mode"])
            elif op == "clear_counter_key":
                voice.clear_counter_key(str(body.get("key")))
            elif op == "always_listen":
                voice.config.set("always_listen", bool(body.get("on")))
            elif op == "microphone":
                name = body.get("name")
                voice.config.set("microphone", name if isinstance(name, str) and name else None)
                voice.open_microphone(voice.config["microphone"])
            else:
                raise ActionError("That request was not understood.")
            await hub.broadcast()
            return {"did": "OK"}
        except ActionError as err:
            return refused(err)

    @app.post("/api/discord-token")
    async def discord_token(request: Request):
        """Saved to .env like every other secret. It is never sent back to any page."""
        try:
            token = (await read_json(request)).get("token")
            token = token.strip() if isinstance(token, str) else ""
            if not re.fullmatch(r"[\w-]{20,}\.[\w-]{4,}\.[\w-]{20,}", token) or len(token) > 200:
                raise ActionError("That doesn't look like a Discord bot token. Copy it again from the Bot page.")
            if env_path:
                save_env_value(env_path, "DISCORD_BOT_TOKEN", token)
            else:
                os.environ["DISCORD_BOT_TOKEN"] = token
            if use_voice:
                await discord.restart_if_on()
            await hub.broadcast()
            return {"did": "Saved."}
        except (ActionError, ValueError) as err:
            return refused(err)

    @app.post("/api/discord")
    async def discord_settings(request: Request):
        try:
            body = await read_json(request)
            op = body.get("op")
            if op == "on":
                await discord.set_on(bool(body.get("on")))
            elif op == "noise":
                await discord.set_noise(body.get("level"))
            elif op == "rename":
                await discord.rename(body.get("id"), body.get("name"))
            elif op == "reset_talk_time":
                await discord.reset_talk_time()
            elif op == "transcribe":
                await discord.set_transcribe(bool(body.get("on")))
            elif op == "me":
                await discord.set_me(body.get("id") or None)
            elif op == "leave_out":
                await discord.leave_out(body.get("id"), bool(body.get("out")))
            else:
                raise ActionError("That request was not understood.")
            return {"did": "OK"}
        except (ActionError, ValueError) as err:
            return refused(err)

    @app.post("/api/option")
    async def option(request: Request):
        try:
            body = await read_json(request)
            name, value = body.get("name"), body.get("value")
            if name == "approve_new_widgets":
                config.set(name, bool(body.get("on")))
            elif name == "vision" and value in MODES:
                config.set(name, value)
                watcher.problem = None
            elif name == "vision_seconds" and value in INTERVALS:
                config.set(name, value)
            elif name == "twitch_channel" and isinstance(value, str):
                config.set(name, re.sub(r"[^A-Za-z0-9_]", "", value.strip().lstrip("#").split("/")[-1])[:25])
            elif name == "shortcut_forget" and isinstance(value, str):
                brain.shortcuts.forget(value, for_good=True)
            elif name == "quick_commands":
                config.set(name, bool(body.get("on")))
            elif name == "chat_alerts":
                config.set(name, bool(body.get("on")))
            elif name == "warning" and value in WARNING_KINDS:
                helpers.set_on(value, bool(body.get("on")))
            elif name == "warning_snooze" and isinstance(value, str):
                helpers.snooze(value)
            elif name == "recap_draft":
                store.add_log(await core.recap_draft(), source="panel")
            elif name == "reminder_done" and isinstance(value, str):
                helpers.done_reminder(value)
            elif name == "pre_stream_check":
                store.add_log(helpers.pre_stream_check(), source="panel")
            elif name == "checklist_clear":
                helpers.clear_checklist()
            elif name == "warning_never_here" and isinstance(value, str):
                helpers.never_on_this_scene(value)
            elif name == "scene_pictures" and value in RULES and body.get("scene") in core.obs.scenes:
                # Whether pictures of one scene may be shown to Claude. Only this page can change it.
                privacy.set_rule(body["scene"], value)
            elif name == "brain_model" and value in ("fast", "smart"):
                config.set(name, value)
            elif name == "notes" and isinstance(value, str):
                config.set(name, value.replace("\r", "").strip()[:MAX_NOTES])
            elif name == "speech_model" and isinstance(value, str):
                if use_voice:
                    asyncio.create_task(voice.change_model(value))  # may download; the panel shows progress
                else:
                    config.set(name, value)
            else:
                raise ActionError("That request was not understood.")
            await hub.broadcast()
            return {"did": "OK"}
        except ActionError as err:
            return refused(err)

    # ---- memory, autonomy and spending ----------------------------------------
    # Only these page-click routes can change what is remembered, how much Producer
    # may do by itself, or the spending limit. Nothing spoken, typed or seen can.

    @app.post("/api/memory")
    async def memory_route(request: Request):
        try:
            body = await read_json(request)
            op = body.get("op")
            did = "OK"
            if op == "add":
                kind = body.get("kind") if body.get("kind") in KINDS else "fact"
                memory.add(kind, body.get("text"), "You typed this on the Memory page")
            elif op == "edit":
                memory.edit(body.get("id"), body.get("text"))
            elif op == "keep":
                item = memory.keep(body.get("id"))
                if item["kind"] in BEHAVIOUR:
                    autonomy.record(BEHAVIOUR[item["kind"]], True)
            elif op in ("delete", "discard"):
                item = memory.delete(body.get("id"))
                if op == "discard" and item["kind"] in BEHAVIOUR:
                    autonomy.record(BEHAVIOUR[item["kind"]], False)
            elif op == "pause":
                memory.set_paused(bool(body.get("on")))
                did = "Learning is paused." if memory.paused else "Learning is back on."
                store.add_log(did, source="system")
            elif op == "wipe":
                count = memory.wipe()
                learner.forget()
                did = f"Wiped everything Producer had learned ({count} items) and its journal."
                store.add_log(did, source="system")
            elif op == "seen":
                memory.mark_seen()
            elif op == "learn_now":
                did = await learner.reflect(asked=True)
            else:
                raise ActionError("That request was not understood.")
            await hub.broadcast()
            return {"did": did}
        except (ActionError, MemoryError) as err:
            return refused(err)

    @app.post("/api/autonomy")
    async def autonomy_route(request: Request):
        try:
            body = await read_json(request)
            op = body.get("op")
            if op == "level":
                did = autonomy.set_level(body.get("id"), body.get("level"))
                store.add_log(did, source="system")
            elif op == "offer":
                did = autonomy.answer_offer(body.get("id"), bool(body.get("accept")))
            elif op == "answer":
                did = await autonomy.answer(body.get("id"), bool(body.get("accept")))
            else:
                raise ActionError("That request was not understood.")
            await hub.broadcast()
            return {"did": did}
        except (ActionError, AutonomyError) as err:
            return refused(err)

    @app.post("/api/costs")
    async def costs_route(request: Request):
        try:
            body = await read_json(request)
            limit = body.get("session_limit") if "session_limit" in body else body.get("limit")
            if limit is not None and (isinstance(limit, bool) or not isinstance(limit, (int, float)) or not 0 < limit <= 10000):
                raise ActionError("Type a number of dollars, or leave it empty for no limit.")
            if "session_limit" in body:
                costs.set_session_limit(limit)
            else:
                costs.set_limit(limit)
            await hub.broadcast()
            return {"did": "Saved."}
        except ActionError as err:
            return refused(err)

    # ---- newly designed widgets waiting for approval -------------------------
    # Only these page-click routes can approve one. Voice, typed requests and
    # background listening have no way to.

    def waiting_design(ref: Any) -> dict[str, Any]:
        design = store.library.items.get(str(ref or ""))
        if not design or not design.get("pending"):
            raise ActionError("That widget is no longer waiting for approval.")
        return design

    @app.post("/api/widget-preview")
    async def widget_preview(request: Request):
        """The design itself, for the control panel to show in the same locked frame the overlay uses."""
        try:
            design = waiting_design((await read_json(request)).get("id"))
            from .looks import clean_knobs, knob_values

            return {"name": design["name"], "html": design["html"], "data": design.get("default_data") or {},
                    "knobs": knob_values(clean_knobs(design.get("knobs")), {})}
        except ActionError as err:
            return refused(err)

    @app.post("/api/widget-approval")
    async def widget_approval(request: Request):
        try:
            body = await read_json(request)
            design = waiting_design(body.get("id"))
            if body.get("accept") and design.get("replaces"):
                store.library.delete(design["id"])
                did = store.replace_design(design["replaces"], design)
                store.add_log(did, source="panel")
                await hub.broadcast()
                asyncio.create_task(brain.check_approved(design["replaces"]))
                return {"did": did}
            if body.get("accept"):
                store.library.save({k: v for k, v in design.items() if k != "pending"})
                did = await core.run({"type": "custom.show", "template": design["id"], "fresh": True}, source="panel")
                asyncio.create_task(brain.check_approved(design["id"]))
                return {"did": did}
            store.library.delete(design["id"])
            store.add_log(f"Discarded the new widget “{design['name']}”", source="panel")
            await hub.broadcast()
            return {"did": "Discarded."}
        except ActionError as err:
            return refused(err)

    @app.post("/api/update")
    async def update(request: Request):
        try:
            op = (await read_json(request)).get("op")
            if updater is None:
                raise ActionError("Updates aren't available in this copy.")
            if op == "check":
                await updater.check()
                return {"did": updater.message}
            if op == "install":
                did = await updater.install()
                store.add_log(did, source="panel")
                return {"did": did}
            if op == "go_back":
                did = await updater.go_back()
                store.add_log(did, source="panel")
                return {"did": did}
            raise ActionError("That request was not understood.")
        except (ActionError, UpdateError) as err:
            return refused(err)

    @app.post("/api/selftest")
    async def run_selftest(request: Request):
        """Producer checks itself on this PC. The Claude part costs about two cents and only runs when asked."""
        try:
            did = await selftest.run(bool((await read_json(request)).get("claude")))
            store.add_log(did, source="panel")
            await hub.broadcast()
            return {"did": did}
        except ActionError as err:
            return refused(err)

    @app.post("/api/diagnostics")
    async def diagnostics_report(request: Request):
        """A report to copy when something isn't working. Shown to you; never sent anywhere by Producer."""
        text = diagnostics.report(
            core.panel_view(),
            logs.tail(getattr(app.state, "log_file", None)),
            updater.view() if updater is not None else None,
        )
        return {"text": text}

    @app.post("/api/chat")
    async def chat_setup(request: Request):
        """Connecting Restream (for Kick chat) and signing in to Twitch. Only this page can do either."""
        try:
            body = await read_json(request)
            op, out = body.get("op"), {"did": "OK"}
            if op == "restream_app":
                restream.save_app(body.get("id"), body.get("secret"))
            elif op == "restream_connect":
                out["open"] = restream.sign_in_address()
            elif op == "restream_forget":
                restream.forget()
            elif op == "twitch_client_id":
                twitch.save_client_id(body.get("value"))
            elif op == "twitch_sign_in":
                await twitch.start_sign_in()
            elif op == "twitch_sign_out":
                twitch.sign_out()
            else:
                raise ActionError("That request was not understood.")
            await hub.broadcast()
            return out
        except (ActionError, ValueError) as err:
            return refused(err)

    @app.get("/restream/callback")
    async def restream_callback(code: str = "", state: str = ""):
        """Where Restream sends your browser back after you allow the connection."""
        said = await restream.finish_sign_in(code, state)
        await hub.broadcast()
        page = ("<!DOCTYPE html><meta charset=utf-8><title>Producer</title><body style='background:#050a06;color:#f2fff5;"
                "font:700 20px Segoe UI,Arial,sans-serif;padding:40px'>" + html.escape(said) + "</body>")
        return HTMLResponse(page)

    @app.post("/gsi/dota")
    async def dota_data(request: Request):
        """Dota's own reports about your match. Data only: it fills in its widgets and timers, nothing else."""
        body = await request.body()
        if len(body) > 1_000_000:
            return JSONResponse({"error": "Too big."}, status_code=413)
        try:
            payload = json.loads(body.decode("utf-8-sig"))
        except ValueError:
            return JSONResponse({"error": "Not understood."}, status_code=400)   # never logged: it carries the token
        if not dota.allowed(payload):
            return JSONResponse({"error": "Not allowed."}, status_code=403)
        if dota.accept(payload):
            await hub.broadcast()
        return {}

    @app.post("/api/dota")
    async def dota_setup(request: Request):
        try:
            body = await read_json(request)
            if body.get("remove"):
                did = dota.remove()
            else:
                did = dota.set_up(str(body.get("folder") or "").strip().strip('"') or None)
            store.add_log(did, source="panel")
            await hub.broadcast()
            return {"did": did}
        except ActionError as err:
            return refused(err)

    async def serve_socket(ws: WebSocket, group: set[WebSocket], view) -> None:
        if not is_local(ws.headers, must_say_where_from=True):
            await ws.close(code=1008)
            return
        await ws.accept()
        group.add(ws)
        try:
            await ws.send_json(view())
            voices = discord.voices_view()
            if voices["people"]:
                await ws.send_json(voices)
            while True:
                # Pages only listen, with one exception: the overlay may report where
                # widgets are on screen. That is read as numbers and nothing else, so
                # no page can ever be used to give commands.
                text = await ws.receive_text()
                if group is hub.overlays:
                    store.measure(text)
        except WebSocketDisconnect:
            pass
        finally:
            group.discard(ws)

    @app.websocket("/ws/overlay")
    async def ws_overlay(ws: WebSocket):
        await serve_socket(ws, hub.overlays, lambda: {**store.overlay_view(), "build": hub.build})

    @app.websocket("/ws/panel")
    async def ws_panel(ws: WebSocket):
        await serve_socket(ws, hub.panels, core.panel_view)

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app
