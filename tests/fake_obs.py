"""A stand-in for OBS's WebSocket server, for testing without OBS.

Run by itself:  python tests/fake_obs.py [port] [password]
"""

from __future__ import annotations

import asyncio
import json
import sys

from websockets.asyncio.server import serve

from producer.obs import auth_string

SALT, CHALLENGE = "salty", "prove-it"


class FakeObs:
    def __init__(self, password: str = "") -> None:
        self.password = password
        self.scenes = ["Just Me", "Markets", "Gaming", "BRB"]
        self.current = "Just Me"
        self.items = {
            scene: [
                {"sceneItemId": 1, "sourceName": "Webcam", "sceneItemEnabled": True},
                {"sceneItemId": 2, "sourceName": "Producer Overlay", "sceneItemEnabled": True},
            ]
            for scene in self.scenes
        }
        self.mutes = {"Desktop Audio": False, "Blue Yeti": False}
        self.recording = False
        self.streaming = False
        self.requests: list[str] = []
        self.clients: set = set()

    async def emit(self, event_type: str, data: dict) -> None:
        message = json.dumps({"op": 5, "d": {"eventType": event_type, "eventIntent": 1, "eventData": data}})
        for ws in list(self.clients):
            await ws.send(message)

    async def handle(self, ws) -> None:
        hello = {"obsStudioVersion": "31.0.0", "obsWebSocketVersion": "5.5.0", "rpcVersion": 1}
        if self.password:
            hello["authentication"] = {"challenge": CHALLENGE, "salt": SALT}
        await ws.send(json.dumps({"op": 0, "d": hello}))
        identify = json.loads(await ws.recv())["d"]
        if self.password and identify.get("authentication") != auth_string(self.password, SALT, CHALLENGE):
            await ws.close(4009, "Authentication failed.")
            return
        await ws.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))
        self.clients.add(ws)
        try:
            async for raw in ws:
                request = json.loads(raw)["d"]
                ok, data, events = self.answer(request["requestType"], request.get("requestData") or {})
                status = {"result": ok, "code": 100 if ok else 600}
                if not ok:
                    status["comment"] = data
                reply = {"requestType": request["requestType"], "requestId": request["requestId"], "requestStatus": status}
                if ok and data:
                    reply["responseData"] = data
                await ws.send(json.dumps({"op": 7, "d": reply}))
                for event in events:
                    await self.emit(*event)
        finally:
            self.clients.discard(ws)

    def answer(self, kind: str, d: dict):
        self.requests.append(kind)
        if kind == "GetSourceScreenshot" and d.get("imageFormat") == "png":
            self.thumbnails = getattr(self, "thumbnails", 0) + 1
            self.thumbnail_width = d.get("imageWidth")
            return True, {"imageData": "data:image/png;base64," + getattr(self, "tiny", "")}, []
        if kind == "GetSourceScreenshot":
            self.screenshots = getattr(self, "screenshots", 0) + 1
            return True, {"imageData": "data:image/jpg;base64," + "A" * 200 + str(getattr(self, "frame", 0))}, []
        if kind == "GetSceneList":
            scenes = [{"sceneName": s, "sceneIndex": i} for i, s in enumerate(reversed(self.scenes))]
            return True, {"currentProgramSceneName": self.current, "scenes": scenes}, []
        if kind == "SetCurrentProgramScene":
            if d.get("sceneName") not in self.scenes:
                return False, "No source was found by that name.", []
            self.current = d["sceneName"]
            return True, None, [("CurrentProgramSceneChanged", {"sceneName": self.current})]
        if kind in ("GetSceneItemList", "GetGroupSceneItemList"):
            if d["sceneName"] not in self.items:
                return False, "No source was found by that name.", []
            return True, {"sceneItems": list(reversed(self.items[d["sceneName"]]))}, []
        if kind == "SetSceneItemEnabled":
            for item in self.items[d["sceneName"]]:
                if item["sceneItemId"] == d["sceneItemId"]:
                    item["sceneItemEnabled"] = d["sceneItemEnabled"]
                    return True, None, [("SceneItemEnableStateChanged", dict(d))]
            return False, "No scene item found.", []
        if kind == "GetSpecialInputs":
            return True, {"desktop1": "Desktop Audio", "desktop2": None, "mic1": "Blue Yeti", "mic2": None, "mic3": None, "mic4": None}, []
        if kind == "GetInputList" and d.get("inputKind") == "browser_source":
            return True, {"inputs": [{"inputName": name, "inputKind": "browser_source"} for name in getattr(self, "browser_sources", {})]}, []
        if kind == "GetInputSettings" and d.get("inputName") in getattr(self, "browser_sources", {}):
            return True, {"inputSettings": {"url": self.browser_sources[d["inputName"]]}}, []
        if kind == "PressInputPropertiesButton":
            self.pressed = getattr(self, "pressed", []) + [(d.get("inputName"), d.get("propertyName"))]
            return True, {}, []
        if kind == "GetInputList":
            return True, {"inputs": [
                {"inputName": "Desktop Audio", "inputKind": "wasapi_output_capture"},
                {"inputName": "Blue Yeti", "inputKind": "wasapi_input_capture"},
                {"inputName": "Webcam", "inputKind": "dshow_input"},
                {"inputName": "Producer Overlay", "inputKind": "browser_source"},
                *({"inputName": name, "inputKind": "ffmpeg_source"} for name in getattr(self, "inputs", {})),
            ]}, []
        if kind == "GetInputMute":
            if d.get("inputName") not in self.mutes:
                return False, "No source was found.", []
            return True, {"inputMuted": self.mutes[d["inputName"]]}, []
        if kind == "SetInputMute":
            self.mutes[d["inputName"]] = d["inputMuted"]
            return True, None, [("InputMuteStateChanged", dict(d))]
        # ---- replay buffer, clips and the replay source ----
        if kind == "GetReplayBufferStatus":
            if getattr(self, "replay_buffer", "off") == "disabled":
                return False, "Replay buffer is not available.", []
            return True, {"outputActive": getattr(self, "replay_buffer", "off") == "on"}, []
        if kind in ("StartReplayBuffer", "StopReplayBuffer"):
            self.replay_buffer = "on" if kind == "StartReplayBuffer" else "off"
            return True, None, []
        if kind == "SaveReplayBuffer":
            self.saves = getattr(self, "saves", 0) + 1
            path = getattr(self, "replay_file", f"C:/Videos/Replay {self.saves}.mp4")
            self.last_replay = path
            return True, None, ([] if getattr(self, "silent_save", False) else [("ReplayBufferSaved", {"savedReplayPath": path})])
        if kind == "GetLastReplayBufferReplay":
            return True, {"savedReplayPath": getattr(self, "last_replay", "")}, []
        if kind == "GetProfileParameter":
            value = getattr(self, "profile", {}).get((d.get("parameterCategory"), d.get("parameterName")))
            return True, {"parameterValue": value, "defaultParameterValue": None}, []
        if kind == "CreateRecordChapter":
            self.chapters = getattr(self, "chapters", []) + [d.get("chapterName")]
            return (True, None, []) if self.recording else (False, "Not recording.", [])
        if kind == "GetSceneItemId":
            for item in self.items.get(d["sceneName"], []):
                if item["sourceName"] == d["sourceName"]:
                    return True, {"sceneItemId": item["sceneItemId"]}, []
            return False, "No scene items were found.", []
        if kind in ("CreateInput", "CreateSceneItem"):
            name = d.get("inputName") or d.get("sourceName")
            new_id = max(i["sceneItemId"] for i in self.items[d["sceneName"]]) + 1
            self.items[d["sceneName"]].append({"sceneItemId": new_id, "sourceName": name, "sceneItemEnabled": bool(d.get("sceneItemEnabled", True)),
                                               "inputKind": d.get("inputKind")})
            if kind == "CreateInput":
                self.inputs = getattr(self, "inputs", {})
                self.inputs[name] = dict(d.get("inputSettings") or {})
                self.monitor = getattr(self, "monitor", {})
                self.monitor.setdefault(name, getattr(self, "new_monitor_type", "OBS_MONITORING_TYPE_NONE"))
            return True, {"sceneItemId": new_id}, []
        if kind == "SetInputSettings":
            self.inputs = getattr(self, "inputs", {})
            self.inputs.setdefault(d["inputName"], {}).update(d["inputSettings"])
            return True, None, []
        if kind == "SetInputAudioMonitorType":
            if getattr(self, "monitor_locked", False):
                return False, "Not supported.", []
            self.monitor[d["inputName"]] = d["monitorType"]
            return True, None, []
        if kind == "GetInputAudioMonitorType":
            return True, {"monitorType": getattr(self, "monitor", {}).get(d["inputName"])}, []
        if kind == "GetVideoSettings":
            return True, {"baseWidth": 1920, "baseHeight": 1080}, []
        if kind == "SetSceneItemTransform":
            self.transforms = getattr(self, "transforms", {})
            self.transforms[d["sceneItemId"]] = d["sceneItemTransform"]
            return True, None, []
        if kind == "GetRecordStatus":
            return True, {"outputActive": self.recording}, []
        if kind == "GetStreamStatus":
            return True, {"outputActive": self.streaming, **getattr(self, "stream_stats", {})}, []
        if kind == "GetStats":
            return True, dict(getattr(self, "stats", {})), []
        if kind in ("StartRecord", "StopRecord"):
            self.recording = kind == "StartRecord"
            return True, None, [("RecordStateChanged", {"outputActive": self.recording})]
        if kind in ("StartStream", "StopStream"):
            self.streaming = kind == "StartStream"
            return True, None, [("StreamStateChanged", {"outputActive": self.streaming})]
        return False, f"Unknown request {kind}", []


async def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 4455
    fake = FakeObs(sys.argv[2] if len(sys.argv) > 2 else "")
    async with serve(fake.handle, "127.0.0.1", port):
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
