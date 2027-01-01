"""Talks to OBS through its built-in WebSocket server (protocol version 5).

Keeps a small picture of OBS (scenes, sources in the current scene, audio
inputs, recording and streaming state) and reconnects by itself if OBS is
closed and reopened.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import itertools
import json
from typing import Any, Awaitable, Callable

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

# General | Scenes | Inputs | Outputs | SceneItems
EVENT_SUBSCRIPTIONS = 1 | 4 | 8 | 64 | 128 | (1 << 16)   # the last one: how loud each audio input is, many times a second
AUTH_FAILED_CLOSE_CODE = 4009
AUDIO_KIND_HINTS = ("wasapi", "coreaudio", "pulse", "alsa", "audio")
# Kinds of source that show a window or a whole screen, and so could show anything that is on it.
SCREEN_KIND_HINTS = ("window_capture", "monitor_capture", "display_capture", "screen_capture", "xshm", "xcomposite", "pipewire")
RETRY_SECONDS = 3
REQUEST_TIMEOUT = 5

MSG_NOT_FOUND = (
    "Can't find OBS. Open OBS and switch on Tools → WebSocket Server Settings → "
    "Enable WebSocket server."
)
MSG_NEEDS_PASSWORD = "OBS needs its WebSocket password. Enter it below."
MSG_WRONG_PASSWORD = "OBS did not accept that password. Check it and enter it again."


class ObsError(Exception):
    """OBS could not do what was asked. The message is shown to the user."""


def auth_string(password: str, salt: str, challenge: str) -> str:
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


class ObsClient:
    def __init__(
        self,
        password: str = "",
        host: str = "127.0.0.1",
        port: int = 4455,
        on_change: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.password = password
        self.url = f"ws://{host}:{port}"
        self.on_change = on_change
        self.connected = False
        self.error: str | None = MSG_NOT_FOUND
        self.needs_password = False
        self.scenes: list[str] = []
        self.current_scene: str | None = None
        self.sources: list[dict[str, Any]] = []
        self.levels: dict[str, float] = {}             # how loud each audio input is right now (0 to 1)
        self.microphones: list[str] = []              # the inputs OBS has set as microphones
        self.on_levels: Callable[[dict[str, float]], None] | None = None
        self.screen_sources: list[str] | None = None   # what in the live scene shows a window or screen; None = couldn't tell
        self.audio: list[dict[str, Any]] = []
        self.recording = False
        self.streaming = False
        self._ws = None
        self._ids = itertools.count(1)
        self._waiting: dict[str, asyncio.Future] = {}
        self._event_waiters: list[tuple[str, Any, asyncio.Future]] = []
        self._refresh_task: asyncio.Task | None = None
        self._retry_now = asyncio.Event()

    # ---- what the control panel sees ---------------------------------------

    def view(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "error": self.error,
            "needs_password": self.needs_password,
            "scenes": self.scenes,
            "current_scene": self.current_scene,
            "sources": self.sources,
            "audio": self.audio,
            "recording": self.recording,
            "streaming": self.streaming,
        }

    def set_password(self, password: str) -> None:
        self.password = password
        self._retry_now.set()

    # ---- connection ---------------------------------------------------------

    async def run(self) -> None:
        """Stay connected to OBS for as long as Producer runs."""
        while True:
            try:
                await self._session()
            except asyncio.CancelledError:
                raise
            except ConnectionClosed as closed:
                code = closed.rcvd.code if closed.rcvd else None
                if code == AUTH_FAILED_CLOSE_CODE:
                    self.needs_password = True
                    self.error = MSG_WRONG_PASSWORD if self.password else MSG_NEEDS_PASSWORD
                else:
                    self.error = MSG_NOT_FOUND
            except _NeedsPassword:
                self.needs_password = True
                self.error = MSG_NEEDS_PASSWORD
            except Exception:
                self.error = MSG_NOT_FOUND
            await self._set_disconnected()
            self._retry_now.clear()
            try:
                await asyncio.wait_for(self._retry_now.wait(), RETRY_SECONDS)
            except asyncio.TimeoutError:
                pass

    async def _set_disconnected(self) -> None:
        was_connected = self.connected
        self.connected = False
        self._ws = None
        for future in self._waiting.values():
            if not future.done():
                future.set_exception(ObsError("OBS disconnected."))
        self._waiting.clear()
        if was_connected or self.error:
            await self._changed()

    async def _session(self) -> None:
        async with connect(
            self.url,
            subprotocols=["obswebsocket.json"],
            open_timeout=3,
            max_size=8 * 1024 * 1024,
            proxy=None,
        ) as ws:
            hello = json.loads(await asyncio.wait_for(ws.recv(), 5))["d"]
            identify: dict[str, Any] = {"rpcVersion": 1, "eventSubscriptions": EVENT_SUBSCRIPTIONS}
            auth = hello.get("authentication")
            if auth:
                if not self.password:
                    raise _NeedsPassword()
                identify["authentication"] = auth_string(
                    self.password, auth["salt"], auth["challenge"]
                )
            await ws.send(json.dumps({"op": 1, "d": identify}))
            identified = json.loads(await asyncio.wait_for(ws.recv(), 5))
            if identified.get("op") != 2:
                raise ObsError("Unexpected reply from OBS.")

            self._ws = ws
            self.connected = True
            self.needs_password = False
            self.error = None
            reader = asyncio.create_task(self._read(ws))
            try:
                await self.refresh()
                await reader
            finally:
                reader.cancel()

    async def _read(self, ws) -> None:
        async for raw in ws:
            message = json.loads(raw)
            op, data = message.get("op"), message.get("d", {})
            if op == 7:
                future = self._waiting.pop(data.get("requestId"), None)
                if future and not future.done():
                    future.set_result(data)
            elif op == 5:
                if data.get("eventType") == "InputVolumeMeters":
                    self._meters(data.get("eventData"))     # many a second: read the numbers, re-read nothing
                else:
                    self._tell_waiters(data.get("eventType"), data.get("eventData"))
                    self._schedule_refresh()

    def wait_for_event(self, name: str, matches: Callable[[dict[str, Any]], bool] | None = None) -> asyncio.Future:
        """A future that completes with the details of the next OBS event of this name. Cancel it when done."""
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._event_waiters.append((name, matches, future))
        return future

    def _tell_waiters(self, name: Any, details: Any) -> None:
        details = details if isinstance(details, dict) else {}
        still_waiting = []
        for wanted, matches, future in self._event_waiters:
            if future.done():
                continue
            if wanted == name and (matches is None or matches(details)):
                future.set_result(details)
            else:
                still_waiting.append((wanted, matches, future))
        self._event_waiters = still_waiting

    def _meters(self, data: Any) -> None:
        """How loud each audio input is right now, as OBS hears it: 0 (silent) to 1 (full)."""
        inputs = data.get("inputs") if isinstance(data, dict) else None
        if not isinstance(inputs, list):
            return
        levels: dict[str, float] = {}
        for item in inputs[:40]:
            name, channels = (item.get("inputName"), item.get("inputLevelsMul")) if isinstance(item, dict) else (None, None)
            if not isinstance(name, str) or not isinstance(channels, list):
                continue
            # Each channel is [level after the fader, peak after the fader, peak before the fader]. The last
            # one is what the device is really picking up, and OBS still reports it while the input is muted.
            peaks = [c[2] for c in channels if isinstance(c, list) and len(c) >= 3 and isinstance(c[2], (int, float))]
            if peaks:
                levels[name] = max(0.0, min(1.0, float(max(peaks))))
        self.levels = levels
        if self.on_levels:
            self.on_levels(levels)

    def _schedule_refresh(self) -> None:
        """OBS changed something. Wait a moment for related events, then re-read."""
        if self._refresh_task and not self._refresh_task.done():
            return

        async def later() -> None:
            await asyncio.sleep(0.15)
            try:
                await self.refresh()
            except (ObsError, ConnectionClosed):
                pass

        self._refresh_task = asyncio.create_task(later())

    async def _changed(self) -> None:
        if self.on_change:
            await self.on_change()

    # ---- requests -----------------------------------------------------------

    async def request(self, request_type: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        ws = self._ws
        if not self.connected or ws is None:
            raise ObsError("OBS is not connected.")
        request_id = str(next(self._ids))
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._waiting[request_id] = future
        payload = {"requestType": request_type, "requestId": request_id}
        if data:
            payload["requestData"] = data
        try:
            await ws.send(json.dumps({"op": 6, "d": payload}))
            reply = await asyncio.wait_for(future, REQUEST_TIMEOUT)
        except asyncio.TimeoutError:
            raise ObsError("OBS did not answer in time.") from None
        except ConnectionClosed:
            raise ObsError("OBS disconnected.") from None
        finally:
            self._waiting.pop(request_id, None)
        status = reply.get("requestStatus", {})
        if not status.get("result"):
            raise ObsError(status.get("comment") or f"OBS refused ({request_type}).")
        return reply.get("responseData") or {}

    async def screenshot(self, width: int = 960) -> str | None:
        """What OBS is sending out right now (the current scene), as a base64 JPEG. None if it can't be had."""
        if not self.connected or not self.current_scene:
            return None
        try:
            data = await self.request("GetSourceScreenshot", {
                "sourceName": self.current_scene,
                "imageFormat": "jpg",
                "imageWidth": max(320, min(1920, int(width))),
                "imageCompressionQuality": 70,
            })
        except ObsError:
            return None
        image = str(data.get("imageData") or "")
        image = image.split(",", 1)[1] if image.startswith("data:") and "," in image else image
        return image if 100 < len(image) < 4_000_000 else None

    async def thumbnail(self, width: int = 64) -> bytes | None:
        """A tiny copy of what OBS is sending out, as PNG bytes, for comparing on this PC. None if it can't be had."""
        if not self.connected or not self.current_scene:
            return None
        try:
            data = await self.request("GetSourceScreenshot", {
                "sourceName": self.current_scene,
                "imageFormat": "png",
                "imageWidth": max(8, min(480, int(width))),
            })
            image = str(data.get("imageData") or "")
            image = image.split(",", 1)[1] if image.startswith("data:") and "," in image else image
            return base64.b64decode(image) if 50 < len(image) < 1_500_000 else None
        except (ObsError, ValueError):
            return None

    async def _screen_sources(self, scene: str, depth: int = 0, group: bool = False) -> list[str]:
        """The names of everything in a scene that shows a window or a whole screen, looking inside scenes within it."""
        found: list[str] = []
        items = await self.request("GetGroupSceneItemList" if group else "GetSceneItemList", {"sceneName": scene})
        for item in items.get("sceneItems", []):
            if not item.get("sceneItemEnabled"):
                continue                     # switched off, so it isn't in the picture
            kind = str(item.get("inputKind") or "").lower()
            name = str(item.get("sourceName") or "")
            if any(hint in kind for hint in SCREEN_KIND_HINTS):
                found.append(name)
            elif item.get("isGroup") or item.get("sourceType") == "OBS_SOURCE_TYPE_SCENE":
                if depth >= 4:
                    raise ObsError("Scenes inside scenes go too deep to check.")
                found += await self._screen_sources(name, depth + 1, bool(item.get("isGroup")))
        return list(dict.fromkeys(found))

    async def refresh_browser_sources(self, address_part: str) -> list[str]:
        """Press "Refresh" on every Browser source whose address contains `address_part`. Returns their names.

        The same as clicking Refresh cache of current page in the source's properties. Used only
        on Producer's own overlay source, when OBS is showing it but the page never loaded.
        """
        done: list[str] = []
        inputs = await self.request("GetInputList", {"inputKind": "browser_source"})
        for item in inputs.get("inputs", []):
            name = str(item.get("inputName") or "")
            if not name or str(item.get("inputKind") or "browser_source") != "browser_source":
                continue
            settings = (await self.request("GetInputSettings", {"inputName": name})).get("inputSettings") or {}
            if address_part in str(settings.get("url") or ""):
                await self.request("PressInputPropertiesButton", {"inputName": name, "propertyName": "refreshnocache"})
                done.append(name)
        return done

    async def health(self) -> dict[str, Any] | None:
        """OBS's own running totals: frames it failed to draw, encode or send, and disk space. None if they can't be had."""
        try:
            stats = await self.request("GetStats")
            stream = await self.request("GetStreamStatus") if self.streaming else {}
        except ObsError:
            return None
        return {
            "drawn": stats.get("renderTotalFrames"), "not_drawn": stats.get("renderSkippedFrames"),
            "encoded": stats.get("outputTotalFrames"), "not_encoded": stats.get("outputSkippedFrames"),
            "sent": stream.get("outputTotalFrames"), "not_sent": stream.get("outputSkippedFrames"),
            "reconnecting": bool(stream.get("outputReconnecting")),
            "disk_mb": stats.get("availableDiskSpace"),
        }

    async def refresh(self) -> None:
        """Re-read everything the control panel shows."""
        scene_list = await self.request("GetSceneList")
        # OBS lists scenes bottom-first; flip to match the order shown in OBS.
        self.scenes = [s.get("sceneName") for s in reversed(scene_list.get("scenes", []))]
        self.current_scene = scene_list.get("currentProgramSceneName")

        self.sources = []
        self.screen_sources = None
        if self.current_scene:
            try:
                self.screen_sources = await self._screen_sources(self.current_scene)
            except ObsError:
                self.screen_sources = None   # couldn't tell, so no picture of this scene is shown to Claude
            items = await self.request("GetSceneItemList", {"sceneName": self.current_scene})
            self.sources = [
                {
                    "id": item.get("sceneItemId"),
                    "name": item.get("sourceName"),
                    "visible": bool(item.get("sceneItemEnabled")),
                }
                for item in reversed(items.get("sceneItems", []))
            ]

        names: list[str] = []
        special = await self.request("GetSpecialInputs")
        names += [name for name in special.values() if name]
        self.microphones = [name for key, name in special.items() if name and str(key).startswith("mic")]
        inputs = await self.request("GetInputList")
        for item in inputs.get("inputs", []):
            kind = str(item.get("inputKind", "")).lower()
            if any(hint in kind for hint in AUDIO_KIND_HINTS):
                names.append(item.get("inputName"))
        audio = []
        for name in dict.fromkeys(names):
            try:
                muted = (await self.request("GetInputMute", {"inputName": name})).get("inputMuted")
            except ObsError:
                continue
            audio.append({"name": name, "muted": bool(muted)})
        self.audio = audio

        self.recording = bool((await self.request("GetRecordStatus")).get("outputActive"))
        self.streaming = bool((await self.request("GetStreamStatus")).get("outputActive"))
        await self._changed()

    # ---- actions ------------------------------------------------------------

    async def set_scene(self, scene: str) -> None:
        await self.request("SetCurrentProgramScene", {"sceneName": scene})
        self.current_scene = scene
        await self.refresh()

    async def set_source_visible(self, source_id: int, visible: bool) -> None:
        await self.request(
            "SetSceneItemEnabled",
            {"sceneName": self.current_scene, "sceneItemId": source_id, "sceneItemEnabled": visible},
        )
        await self.refresh()

    async def set_muted(self, name: str, muted: bool) -> None:
        await self.request("SetInputMute", {"inputName": name, "inputMuted": muted})
        await self.refresh()

    async def set_recording(self, active: bool) -> None:
        await self.request("StartRecord" if active else "StopRecord")
        self.recording = active
        await self._changed()

    async def set_streaming(self, active: bool) -> None:
        await self.request("StartStream" if active else "StopStream")
        self.streaming = active
        await self._changed()


class _NeedsPassword(Exception):
    pass
