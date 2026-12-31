"""Clips and instant replay, using OBS's own replay buffer. Nothing new to install.

"Clip that" saves what OBS has been keeping in its replay buffer (the last
couple of minutes) to a file, the way OBS's own button does, and marks the
moment in the recording if one is running.

"Replay the last 20 seconds" saves the buffer, cuts off the last part, and
plays it in a corner of the stream through a source called "Producer Replay".
The replay's sound goes to the stream only: the source's "audio monitoring" is
set to off, and Producer checks that before every replay and refuses to play
if it is anything else, so a replay can never come out of your speakers.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any

from .obs import ObsClient, ObsError

log = logging.getLogger("producer.clips")

REPLAY_SOURCE = "Producer Replay"
DEFAULT_REPLAY = 20              # seconds, when you don't say how much
MIN_REPLAY, MAX_REPLAY = 3, 120
SAVE_WAIT = 12                   # seconds to wait for OBS to finish writing the file
CLIP_GAP = 5                     # a second "clip that" within this many seconds is the same clip
KEEP_REPLAYS = 12                # trimmed replay files kept before the oldest is deleted


class ClipError(Exception):
    """Shown to the streamer."""


def trim_last(source: Path, target: Path, seconds: float) -> float:
    """Copy the last part of a video file into a new file, without re-encoding. Returns how long the new file is.

    Uses the video library that comes with the speech-to-text, so nothing extra is installed.
    A copy can only start on a "key frame", so the result may be a second or two longer than asked.
    """
    import av

    with av.open(str(source)) as original:
        length = float(original.duration or 0) / av.time_base
        if length <= 0:
            raise ClipError("The clip OBS saved looks empty.")
        start = max(0.0, length - seconds)
        with av.open(str(target), "w") as output:
            streams = {}
            for stream in original.streams:
                if stream.type not in ("video", "audio"):
                    continue
                if hasattr(output, "add_stream_from_template"):
                    streams[stream.index] = output.add_stream_from_template(stream)
                else:
                    streams[stream.index] = output.add_stream(template=stream)
            if not streams:
                raise ClipError("The clip OBS saved has no picture or sound in it.")
            if start > 0:
                original.seek(int(start * av.time_base))
            first: dict[int, int] = {}
            for packet in original.demux(*[s for s in original.streams if s.index in streams]):
                if packet.dts is None:
                    continue
                first.setdefault(packet.stream.index, packet.dts)
                # Start the new file's clock at zero so the player doesn't wait.
                packet.dts -= first[packet.stream.index]
                if packet.pts is not None:
                    packet.pts = max(packet.pts - first[packet.stream.index], 0)
                packet.stream = streams[packet.stream.index]
                output.mux(packet)
    with av.open(str(target)) as made:
        return float(made.duration or 0) / av.time_base


class Clips:
    def __init__(self, obs: ObsClient, folder: Path | None = None) -> None:
        self.obs = obs
        self.folder = folder            # where trimmed replays are kept; None = play the whole saved file
        self.moments: list[dict[str, Any]] = []   # this session's clips: when, the file, and a note
        self._last_clip = 0.0
        self._hide: asyncio.Task | None = None

    # ---- clip that ------------------------------------------------------------

    async def buffer_seconds(self) -> int | None:
        """How long OBS's replay buffer is set to, read from OBS and never assumed."""
        try:
            mode = (await self.obs.request("GetProfileParameter", {"parameterCategory": "Output", "parameterName": "Mode"})).get("parameterValue")
            section = "AdvOut" if str(mode).lower().startswith("adv") else "SimpleOutput"
            answer = await self.obs.request("GetProfileParameter", {"parameterCategory": section, "parameterName": "RecRBTime"})
            value = answer.get("parameterValue") or answer.get("defaultParameterValue")
            return int(float(value)) if value else None
        except (ObsError, ValueError, TypeError):
            return None

    async def _buffer_running(self) -> bool:
        try:
            return bool((await self.obs.request("GetReplayBufferStatus")).get("outputActive"))
        except ObsError:
            raise ClipError("OBS's replay buffer is switched off. Turn it on in OBS: Settings → Output → Replay Buffer → "
                            "Enable Replay Buffer, then click Start Replay Buffer.") from None

    async def set_buffer(self, on: bool) -> str:
        if await self._buffer_running() == on:
            raise ClipError("The replay buffer is already running." if on else "The replay buffer isn't running.")
        await self.obs.request("StartReplayBuffer" if on else "StopReplayBuffer")
        return "Started the replay buffer" if on else "Stopped the replay buffer"

    async def _save(self) -> Path:
        if not await self._buffer_running():
            raise ClipError("The replay buffer isn't running, so there is nothing to save. Say “start the replay buffer”, "
                            "or click Start Replay Buffer in OBS.")
        saved = self.obs.wait_for_event("ReplayBufferSaved")
        try:
            await self.obs.request("SaveReplayBuffer")
            try:
                path = (await asyncio.wait_for(saved, SAVE_WAIT)).get("savedReplayPath")
            except asyncio.TimeoutError:
                path = (await self.obs.request("GetLastReplayBufferReplay")).get("savedReplayPath")
        except ObsError as err:
            raise ClipError(f"OBS couldn't save the clip: {err}") from None
        finally:
            saved.cancel()
        if not path:
            raise ClipError("OBS didn't say where it saved the clip.")
        return Path(str(path))

    async def clip(self, note: str = "") -> str:
        now = time.time()
        if now - self._last_clip < CLIP_GAP and self.moments:
            return f"Already clipped that ({self.moments[-1]['file']})"
        path = await self._save()
        self._last_clip = now
        seconds = await self.buffer_seconds()
        note = " ".join(str(note or "").split())[:80]
        self.moments.append({"at": now, "file": path.name, "note": note})
        chapter = ""
        if self.obs.recording:
            try:
                # A named mark in the recording itself, where the file type allows it.
                await self.obs.request("CreateRecordChapter", {"chapterName": note or "Clip"})
                chapter = ", and marked it in the recording"
            except ObsError:
                pass
        length = f"the last {seconds} seconds" if seconds else "the replay buffer"
        return f"Clipped {length} to {path.name}{chapter}" + (f" ({note})" if note else "")

    # ---- instant replay -----------------------------------------------------------

    async def replay(self, seconds: Any = None, slow: bool = False) -> str:
        try:
            wanted = float(seconds) if seconds else DEFAULT_REPLAY
        except (TypeError, ValueError):
            wanted = DEFAULT_REPLAY
        limit = await self.buffer_seconds() or MAX_REPLAY
        wanted = max(MIN_REPLAY, min(wanted, limit, MAX_REPLAY))
        scene = self.obs.current_scene
        if not scene:
            raise ClipError("OBS has no scene showing.")
        item_id = await self._ready_source(scene)
        saved = await self._save()
        playing, length = saved, None
        if self.folder is not None:
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                target = self.folder / f"replay-{int(time.time() * 1000)}{saved.suffix or '.mp4'}"
                length = await asyncio.to_thread(trim_last, saved, target, wanted)
                playing = target
                self._tidy()
            except ClipError:
                raise
            except Exception:
                log.warning("Couldn't cut the replay down, so the whole clip will play", exc_info=True)
        try:
            await self.obs.request("SetInputSettings", {"inputName": REPLAY_SOURCE, "overlay": True, "inputSettings": {
                "is_local_file": True, "local_file": str(playing), "looping": False, "restart_on_activate": True,
                "clear_on_media_end": True, "close_when_inactive": True, "speed_percent": 50 if slow else 100,
            }})
            await self._check_silent_here()
            await self.obs.request("SetSceneItemEnabled", {"sceneName": scene, "sceneItemId": item_id, "sceneItemEnabled": True})
        except ObsError as err:
            raise ClipError(f"OBS couldn't play the replay: {err}") from None
        shown_for = (length or limit) * (2 if slow else 1) + 1.5
        if self._hide:
            self._hide.cancel()
        self._hide = asyncio.create_task(self._hide_after(scene, item_id, shown_for))
        said = f"the last {round(length or wanted)} seconds" if length else "the whole replay buffer"
        return f"Replaying {said}{' in slow motion' if slow else ''} in the corner"

    async def stop_replay(self) -> str:
        scene = self.obs.current_scene
        if self._hide:
            self._hide.cancel()
            self._hide = None
        try:
            item = await self.obs.request("GetSceneItemId", {"sceneName": scene, "sourceName": REPLAY_SOURCE})
            await self.obs.request("SetSceneItemEnabled", {"sceneName": scene, "sceneItemId": item["sceneItemId"], "sceneItemEnabled": False})
        except ObsError:
            raise ClipError("No replay is showing.") from None
        return "Stopped the replay"

    async def _hide_after(self, scene: str, item_id: int, seconds: float) -> None:
        ended = self.obs.wait_for_event("MediaInputPlaybackEnded", lambda data: data.get("inputName") == REPLAY_SOURCE)
        try:
            await asyncio.wait_for(ended, seconds)
        except asyncio.TimeoutError:
            pass
        finally:
            ended.cancel()
        try:
            await self.obs.request("SetSceneItemEnabled", {"sceneName": scene, "sceneItemId": item_id, "sceneItemEnabled": False})
        except ObsError:
            pass

    async def _ready_source(self, scene: str) -> int:
        """Make sure the replay source exists in this scene, hidden, in the corner, with its sound going to the stream only."""
        obs = self.obs
        try:
            item_id = (await obs.request("GetSceneItemId", {"sceneName": scene, "sourceName": REPLAY_SOURCE}))["sceneItemId"]
        except ObsError:
            try:
                kinds = [i.get("inputName") for i in (await obs.request("GetInputList")).get("inputs", [])]
                if REPLAY_SOURCE in kinds:
                    made = await obs.request("CreateSceneItem", {"sceneName": scene, "sourceName": REPLAY_SOURCE, "sceneItemEnabled": False})
                else:
                    made = await obs.request("CreateInput", {
                        "sceneName": scene, "inputName": REPLAY_SOURCE, "inputKind": "ffmpeg_source", "sceneItemEnabled": False,
                        "inputSettings": {"is_local_file": True, "local_file": "", "looping": False},
                    })
                item_id = made["sceneItemId"]
                video = await obs.request("GetVideoSettings")
                width, height = int(video.get("baseWidth") or 1920), int(video.get("baseHeight") or 1080)
                box_w, box_h = round(width / 3), round(height / 3)
                await obs.request("SetSceneItemTransform", {"sceneName": scene, "sceneItemId": item_id, "sceneItemTransform": {
                    "positionX": width - box_w - round(width * 0.02), "positionY": height - box_h - round(height * 0.04),
                    "boundsType": "OBS_BOUNDS_SCALE_INNER", "boundsWidth": box_w, "boundsHeight": box_h, "boundsAlignment": 0,
                }})
            except (ObsError, KeyError) as err:
                raise ClipError(f"Couldn't set up the replay source in OBS: {err}") from None
        try:
            await obs.request("SetInputAudioMonitorType", {"inputName": REPLAY_SOURCE, "monitorType": "OBS_MONITORING_TYPE_NONE"})
        except ObsError:
            pass   # checked properly just below, whichever way OBS wants it set
        await self._check_silent_here()
        return int(item_id)

    async def _check_silent_here(self) -> None:
        """The rule: no sound from Producer through your speakers. If OBS would play the replay to you, don't play it."""
        try:
            kind = (await self.obs.request("GetInputAudioMonitorType", {"inputName": REPLAY_SOURCE})).get("monitorType")
        except ObsError as err:
            raise ClipError(f"Couldn't check where the replay's sound would go, so I won't play it: {err}") from None
        if kind != "OBS_MONITORING_TYPE_NONE":
            raise ClipError("The “Producer Replay” source is set to play its sound through your speakers or headphones "
                            "(Audio Monitoring). I won't play a replay like that. In OBS: Edit → Advanced Audio Properties → "
                            "Producer Replay → Audio Monitoring → Monitor Off.")

    def _tidy(self) -> None:
        if not self.folder:
            return
        files = sorted(self.folder.glob("replay-*"), key=lambda f: f.stat().st_mtime)
        for old in files[:-KEEP_REPLAYS]:
            try:
                old.unlink()
            except OSError:
                pass
