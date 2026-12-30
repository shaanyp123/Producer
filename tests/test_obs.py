import asyncio

import pytest
from websockets.asyncio.server import serve

from fake_obs import FakeObs
from producer.core import Core
from producer.obs import MSG_NEEDS_PASSWORD, MSG_WRONG_PASSWORD, ObsClient
from producer.state import ActionError, Store


async def wait_for(check, timeout=3.0):
    end = asyncio.get_running_loop().time() + timeout
    while not check():
        assert asyncio.get_running_loop().time() < end, "timed out"
        await asyncio.sleep(0.02)


class Rig:
    """Producer's core connected to a fake OBS."""

    def __init__(self, obs_password="", client_password=""):
        self.fake = FakeObs(obs_password)
        self.client_password = client_password

    async def __aenter__(self):
        self.server = await serve(self.fake.handle, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]
        self.obs = ObsClient(password=self.client_password, port=port)
        self.core = Core(Store(), self.obs)
        self.task = asyncio.create_task(self.obs.run())
        return self

    async def __aexit__(self, *exc):
        self.task.cancel()
        self.server.close()

    async def connected(self):
        await wait_for(lambda: self.obs.connected and self.obs.scenes)


def run(coro):
    return asyncio.run(coro)


def test_reads_obs_and_switches_scene_with_undo():
    async def go():
        async with Rig() as rig:
            await rig.connected()
            assert rig.obs.scenes == ["Just Me", "Markets", "Gaming", "BRB"]
            assert [a["name"] for a in rig.obs.audio] == ["Desktop Audio", "Blue Yeti"]
            assert await rig.core.run({"type": "obs.scene", "scene": "brb"}) == "Switched to scene BRB"
            assert rig.fake.current == "BRB"
            await rig.core.run({"type": "undo"})
            assert rig.fake.current == "Just Me"
    run(go())


def test_sources_mute_and_recording_with_undo():
    async def go():
        async with Rig() as rig:
            await rig.connected()
            await rig.core.run({"type": "obs.source", "source": "webcam", "visible": False})
            assert rig.fake.items["Just Me"][0]["sceneItemEnabled"] is False
            await rig.core.run({"type": "obs.mute", "input": "Blue Yeti", "muted": True})
            assert rig.fake.mutes["Blue Yeti"] is True
            await rig.core.run({"type": "obs.record", "active": True})
            assert rig.fake.recording is True
            for _ in range(3):
                await rig.core.run({"type": "undo"})
            assert rig.fake.recording is False
            assert rig.fake.mutes["Blue Yeti"] is False
            assert rig.fake.items["Just Me"][0]["sceneItemEnabled"] is True
    run(go())


def test_undo_mixes_widgets_and_obs_in_order():
    async def go():
        async with Rig() as rig:
            await rig.connected()
            await rig.core.run({"type": "widget.create", "kind": "counter", "title": "Deaths"})
            await rig.core.run({"type": "obs.scene", "scene": "Gaming"})
            await rig.core.run({"type": "counter.add", "id": "deaths", "delta": 1})
            await rig.core.run({"type": "undo"})
            assert rig.core.store.widgets["deaths"]["items"][0]["value"] == 0
            assert rig.fake.current == "Gaming"
            await rig.core.run({"type": "undo"})
            assert rig.fake.current == "Just Me"
    run(go())


def test_stream_never_starts_or_stops_without_confirm():
    async def go():
        async with Rig() as rig:
            await rig.connected()
            did = await rig.core.run({"type": "obs.stream", "active": True}, source="voice")
            assert did.startswith("Waiting for you to confirm")
            assert rig.fake.streaming is False
            assert "StartStream" not in rig.fake.requests
            pending = rig.core.panel_view()["confirm"]
            with pytest.raises(ActionError):
                await rig.core.confirm("wrong-id", True)
            assert rig.fake.streaming is False
            await rig.core.confirm(pending["id"], False)
            assert rig.fake.streaming is False and rig.core.panel_view()["confirm"] is None
            with pytest.raises(ActionError):
                await rig.core.confirm(pending["id"], True)

            await rig.core.run({"type": "obs.stream", "active": True})
            await rig.core.confirm(rig.core.panel_view()["confirm"]["id"], True)
            assert rig.fake.streaming is True
            # Undo must never touch the stream.
            with pytest.raises(ActionError):
                await rig.core.run({"type": "undo"})
            assert rig.fake.streaming is True

            await rig.core.run({"type": "obs.stream", "active": False})
            assert rig.fake.streaming is True
    run(go())


def test_confirm_expires():
    async def go():
        async with Rig() as rig:
            await rig.connected()
            await rig.core.run({"type": "obs.stream", "active": True})
            pending = rig.core.pending
            pending["expires"] = 0
            with pytest.raises(ActionError):
                await rig.core.confirm(pending["id"], True)
            assert rig.fake.streaming is False
    run(go())


def test_password_flow():
    async def go():
        async with Rig(obs_password="hunter2") as rig:
            await wait_for(lambda: rig.obs.needs_password)
            assert rig.obs.error == MSG_NEEDS_PASSWORD and not rig.obs.connected
            rig.obs.set_password("wrong")
            await wait_for(lambda: rig.obs.error == MSG_WRONG_PASSWORD)
            rig.obs.set_password("hunter2")
            await rig.connected()
            assert rig.obs.error is None and not rig.obs.needs_password
    run(go())


def test_follows_changes_made_inside_obs_and_reconnects():
    async def go():
        async with Rig() as rig:
            await rig.connected()
            rig.fake.current = "Markets"
            await rig.fake.emit("CurrentProgramSceneChanged", {"sceneName": "Markets"})
            await wait_for(lambda: rig.obs.current_scene == "Markets")
            for ws in list(rig.fake.clients):
                await ws.close()
            await wait_for(lambda: not rig.obs.connected)
            with pytest.raises(ActionError):
                await rig.core.run({"type": "obs.scene", "scene": "BRB"})
            await wait_for(lambda: rig.obs.connected, timeout=6)
    run(go())


def test_unknown_names_are_refused():
    async def go():
        async with Rig() as rig:
            await rig.connected()
            for action in (
                {"type": "obs.scene", "scene": "Nope"},
                {"type": "obs.scene", "scene": "Just Me"},
                {"type": "obs.source", "source": "Nope", "visible": True},
                {"type": "obs.mute", "input": "Nope", "muted": True},
                {"type": "obs.record", "active": False},
                {"type": "obs.delete_everything"},
            ):
                with pytest.raises(ActionError):
                    await rig.core.run(action)
    run(go())


def test_a_tiny_copy_of_the_picture_is_fetched_for_comparing_on_this_pc():
    import base64

    from producer.picture import read_png
    from test_picture import REAL_PNG

    async def go():
        async with Rig() as rig:
            assert await rig.obs.thumbnail() is None                  # OBS not connected yet
            await rig.connected()
            rig.fake.tiny = base64.b64encode(REAL_PNG).decode()
            picture = read_png(await rig.obs.thumbnail())
            assert (picture.width, picture.height) == (64, 36) and rig.fake.thumbnail_width == 64
            assert getattr(rig.fake, "screenshots", 0) == 0          # the full picture was not asked for
            rig.fake.tiny = ""                                        # an OBS that gives nothing back
            assert await rig.obs.thumbnail() is None
    run(go())
