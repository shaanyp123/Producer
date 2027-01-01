"""The panic button, the per-stream spending cap, and the overlay repairing itself."""
import asyncio

import pytest
from websockets.asyncio.server import serve

from producer.autonomy import Autonomy
from producer.brain import tool_to_action
from producer.chat import Chat
from producer.config import Config
from producer.core import Core
from producer.costs import Costs
from producer.events import Events
from producer.helpers import Helpers
from producer.obs import ObsClient
from producer.quick import quick_action
from producer.routines import Routines
from producer.state import ActionError, Store

from fake_obs import FakeObs


def test_pause_everything_stops_every_automatic_thing_and_nothing_you_ask_for():
    async def go():
        core = Core(Store(), ObsClient(port=1))
        config, events = Config(), Events()
        costs, autonomy = Costs(), Autonomy()
        costs.paused = autonomy.paused = lambda: core.paused
        core.on_pause.append(lambda on: autonomy.suggestions.clear() if on else None)
        routines = Routines(core, config, events)
        core.routines = routines
        chat = Chat(core, config, events)
        config.set("chat_alerts", True)
        core.store.apply({"type": "widget.create", "kind": "counter", "title": "Deaths"})
        routines.create("dota_death", [{"do": "add_to_counter", "target": "deaths"}])
        autonomy.register("dota.clips", "Clips", "x")
        ran = []
        await autonomy.propose("dota.clips", "Save a clip", "a rampage", lambda: ran.append(1) or "clipped")
        assert len(autonomy.suggestions) == 1
        core.obs.connected = True
        await core.run({"type": "obs.stream", "active": True})
        assert core.pending is not None

        assert quick_action("Panic!", core) == quick_action("pause everything", core) == {"type": "pause.set", "on": True}
        did = await core.run(tool_to_action("pause_everything", {}))
        assert did.startswith("Paused.") and core.paused
        assert core.pending is None and autonomy.suggestions == {}            # nothing left over to click by accident
        for feature in ("watching", "trackers", "learning", "checking"):
            assert not costs.allowed(feature)
        assert costs.allowed("requests") and costs.allowed("designing")       # what you ask for is never stopped
        autonomy.set_level("dota.clips", "tell")
        assert await autonomy.propose("dota.clips", "Save a clip", "a rampage", lambda: ran.append(1) or "clipped") == "off" and ran == []
        events.announce("dota.death")
        chat.receive("twitch", "Raider", kind="raid", detail="50 viewers")
        await asyncio.sleep(0.1)
        assert core.store.find("deaths")["items"][0]["value"] == 0 and len(core.store.widgets) == 1
        assert (await core.run({"type": "counter.add", "id": "deaths", "delta": 1})) == "Deaths: +1 → 1"     # your own request works as normal

        with pytest.raises(ActionError, match="never does that by itself"):
            await core.execute({"type": "pause.set", "on": False}, automatic=True)          # nothing automatic can un-pause itself
        assert quick_action("resume", core) == {"type": "pause.set", "on": False}
        assert (await core.run(tool_to_action("pause_everything", {"resume": True}))).startswith("Resumed.")
        events.announce("dota.death")
        await asyncio.sleep(0.1)
        assert core.store.find("deaths")["items"][0]["value"] == 2 and costs.allowed("watching")
    asyncio.run(go())


def test_pause_survives_a_restart_and_shows_in_the_panel(tmp_path):
    from test_server import BASE, PORT, client
    c = client(tmp_path)
    assert c.post("/api/action", json={"type": "pause.set", "on": True}).status_code == 200
    again = client(tmp_path)                                   # Producer restarted: still paused until you resume
    with again.websocket_connect("/ws/panel", headers={"Host": f"127.0.0.1:{PORT}", "Origin": BASE}) as panel:
        assert panel.receive_json()["paused"] is True
    assert again.post("/api/action", json={"type": "pause.set", "on": False}).status_code == 200


def test_a_limit_for_one_stream_pauses_the_automatic_spending_only(tmp_path):
    from types import SimpleNamespace as NS
    costs = Costs(tmp_path / "costs.json")
    answer = NS(model="claude-haiku-5-5", usage=NS(input_tokens=200_000, output_tokens=20_000))
    costs.set_session_limit(0.5)
    costs.add("watching", answer)
    assert costs.session_total() > 0 and not costs.over_session and costs.allowed("watching")
    while not costs.over_session:
        costs.add("watching", answer)
    assert not costs.allowed("watching") and not costs.allowed("trackers") and costs.allowed("requests")
    assert costs.view()["over_session"] and costs.view()["session_limit"] == 0.5
    fresh = Costs(tmp_path / "costs.json")                      # the next stream starts from zero, with the same limit
    assert fresh.session_limit == 0.5 and not fresh.over_session and fresh.allowed("watching")
    fresh.set_session_limit(None)
    assert Costs(tmp_path / "costs.json").session_limit is None
    from test_server import client
    c = client(tmp_path / "s")
    assert c.post("/api/costs", json={"session_limit": 2}).status_code == 200
    assert c.post("/api/costs", json={"session_limit": -1}).status_code == 400


def test_a_blank_overlay_in_obs_is_refreshed_once_and_only_producers_own():
    async def go():
        fake = FakeObs()
        fake.browser_sources = {"Producer Overlay": "http://127.0.0.1:4747/overlay", "Alerts": "https://streamlabs.example/alerts",
                                "Old overlay": "http://127.0.0.1:9999/overlay"}
        server = await serve(fake.handle, "127.0.0.1", 0)
        obs = ObsClient(port=server.sockets[0].getsockname()[1])
        task = asyncio.create_task(obs.run())
        for _ in range(100):
            if obs.connected and obs.scenes:
                break
            await asyncio.sleep(0.02)
        core = Core(Store(), obs)
        clock, overlays = [1000.0], [0]
        h = Helpers(core, Config(), Events(now=lambda: clock[0]), now=lambda: clock[0])
        h.overlay_count, h.overlay_address = (lambda: overlays[0]), ":4747/overlay"
        await h.check()
        clock[0] += 10; await h.check()
        assert not getattr(fake, "pressed", [])                 # a short gap is normal (OBS starting up): wait
        clock[0] += 15; await h.check()
        assert fake.pressed == [("Producer Overlay", "refreshnocache")]         # only its own source, never someone else's
        assert "refreshed “Producer Overlay”" in core.store.log[0]["did"]
        clock[0] += 30; await h.check()
        assert len(fake.pressed) == 1                           # not again straight away
        clock[0] += 120; await h.check()
        assert len(fake.pressed) == 2
        overlays[0] = 1
        clock[0] += 300; await h.check(); clock[0] += 300; await h.check()
        assert len(fake.pressed) == 2                           # the overlay is back: leave it alone
        overlays[0] = 0
        core.paused = True
        clock[0] += 300; await h.check(); clock[0] += 300; await h.check()
        assert len(fake.pressed) == 2                           # paused: nothing by itself
        task.cancel(); server.close()
    asyncio.run(go())
