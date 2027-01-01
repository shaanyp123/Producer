"""Routines: made only by the streamer, limited in what they can do, and honest about every run."""
import asyncio

import pytest

from producer.brain import tool_to_action
from producer.config import Config
from producer.core import Core
from producer.events import Events
from producer.obs import ObsClient
from producer.routines import Routines
from producer.state import ActionError, Store

from websockets.asyncio.server import serve

from fake_obs import FakeObs


class Stop:
    """Closes the fake OBS at the end of a test."""

    def __init__(self, task, server):
        self.task, self.server = task, server

    def cancel(self):
        self.task.cancel()
        self.server.close()


class NoFake:
    async def stop(self):
        return None


async def rig():
    fake = FakeObs()
    server = await serve(fake.handle, "127.0.0.1", 0)
    obs = ObsClient(port=server.sockets[0].getsockname()[1])
    task = asyncio.create_task(obs.run())
    for _ in range(100):
        if obs.connected and obs.scenes:
            break
        await asyncio.sleep(0.02)
    core = Core(Store(), obs)
    clock = [5000.0]
    events = Events(now=lambda: clock[0])
    routines = Routines(core, Config(), events, now=lambda: clock[0])
    core.routines = routines
    core.store.apply({"type": "widget.create", "kind": "counter", "title": "Deaths"})
    return routines, core, events, clock, NoFake(), Stop(task, server)


async def settle():
    for _ in range(12):
        await asyncio.sleep(0.02)


def log(core):
    return [e["did"] for e in core.store.log if e["source"] == "routine"]


def test_a_routine_you_ask_for_runs_when_its_moment_comes_and_says_so():
    async def go():
        routines, core, events, clock, fake, task = await rig()
        scenes = core.obs.scenes
        did = await core.run(tool_to_action("routine", {"when": "go_live", "steps": [
            {"do": "switch_scene", "target": scenes[1].lower()}, {"do": "add_to_counter", "target": "deaths", "amount": 2},
            {"do": "hide_widget", "target": "no such widget"}]}))
        assert did.startswith("New routine. When I go live: switch to") and "add 2 to deaths" in did
        events.announce("stream.started")
        await settle()
        assert core.obs.current_scene == scenes[1] and core.store.find("deaths")["items"][0]["value"] == 2
        said = log(core)[0]
        assert "(routine: when i go live)" in said and "couldn't hide the no such widget widget" in said   # a step that fails is reported; the rest still ran
        assert routines.view()["routines"][0]["runs"] == 1
        events.announce("stream.started", resumed=True)          # Producer restarted mid-stream: you did not just go live
        clock[0] += 60
        events.announce("stream.started", resumed=True)
        await settle()
        assert routines.view()["routines"][0]["runs"] == 1
        task.cancel(); await fake.stop()
    asyncio.run(go())


def test_what_the_game_reports_can_only_change_what_is_displayed():
    async def go():
        routines, core, events, clock, fake, task = await rig()
        for step in ({"do": "mute", "target": "mic"}, {"do": "start_recording"}, {"do": "clip"}, {"do": "remind_me", "amount": 5, "text": "x"}):
            with pytest.raises(ActionError, match="only change what's displayed"):
                routines.create("dota_match_starts", [step])
        assert "When I die in Dota: add 1 to deaths" in routines.create("dota_death", [{"do": "add_to_counter", "target": "deaths"}])
        routines.create("dota_win", [{"do": "switch_scene", "target": core.obs.scenes[1]}])
        events.announce("dota.death")
        events.announce("dota.match_ended", result="loss")       # a loss: the win routine stays put
        await settle()
        assert core.store.find("deaths")["items"][0]["value"] == 1 and core.obs.current_scene == core.obs.scenes[0]
        # Even if a forbidden step were somehow stored, it is refused again at run time.
        stored = routines._all()
        stored[0]["steps"] = [{"do": "mute", "target": "mic"}, {"do": "go_live"}]
        routines.config.set("routines", stored)
        clock[0] += 60
        events.announce("dota.death")
        await settle()
        assert "a routine isn't allowed to do that" in log(core)[0] and not any(a["muted"] for a in core.obs.audio)
        task.cancel(); await fake.stop()
    asyncio.run(go())


def test_a_routine_can_never_touch_the_stream_the_title_or_other_routines():
    async def go():
        routines, core, events, clock, fake, task = await rig()
        for bad in ([{"do": "start_stream"}], [{"do": "go_live"}], [{"do": "set_title", "target": "x"}], [{"do": "remove_widget", "target": "deaths"}],
                    [{"do": "make_routine"}], [], "start the stream", [{"do": "switch_scene"}], [{"do": "switch_scene", "target": "a"}] * 7):
            with pytest.raises(ActionError):
                routines.create("go_live", bad)
        for bad_when in ("chat_raid", "chat_message", "discord_said", "someone_types", "", None):
            with pytest.raises(ActionError, match="can't set a routine off"):
                routines.create(bad_when, [{"do": "clip"}])
        for action in ({"type": "obs.stream", "active": True}, {"type": "routine.create", "when": "go_live", "steps": [{"do": "clip"}]},
                       {"type": "routine.remove", "id": "x"}, {"type": "widget.remove", "id": "deaths"}, {"type": "twitch.title", "title": "x"}, {"type": "undo"}):
            with pytest.raises(ActionError, match="never does that by itself"):
                await core.execute(action, automatic=True)
        assert routines.view()["routines"] == [] and not core.obs.streaming and core.pending is None
        task.cancel(); await fake.stop()
    asyncio.run(go())


def test_routines_cannot_chase_each_other_in_circles():
    async def go():
        routines, core, events, clock, fake, task = await rig()
        a, b = core.obs.scenes[0], core.obs.scenes[1]
        routines.create("scene_is", [{"do": "switch_scene", "target": b}], scene=a)
        routines.create("scene_is", [{"do": "switch_scene", "target": a}], scene=b)
        events.announce("scene.changed", scene=a)
        await settle()
        events.announce("scene.changed", scene=b)                 # the change the first routine made: does not set off the second
        await settle()
        assert core.obs.current_scene == b and sum(r["runs"] for r in routines.view()["routines"]) == 1
        routines.create("dota_death", [{"do": "add_to_counter", "target": "deaths"}])
        for _ in range(20):                                       # the same thing over and over, inside ten seconds
            events.announce("dota.death")
            await asyncio.sleep(0.01)
        await settle()
        assert core.store.find("deaths")["items"][0]["value"] == 1
        for n in range(8):                                        # and many different ones inside a minute
            routines.create("recording_starts", [{"do": "add_to_counter", "target": "deaths"}])
        clock[0] += 11
        events.announce("recording.started")
        await settle()
        assert core.store.find("deaths")["items"][0]["value"] <= 1 + 6
        task.cancel(); await fake.stop()
    asyncio.run(go())


def test_undoing_a_routine_twice_running_switches_it_off_and_being_left_alone_counts_for_it():
    async def go():
        routines, core, events, clock, fake, task = await rig()
        routines.create("dota_death", [{"do": "add_to_counter", "target": "deaths"}])

        async def die(then_undo):
            clock[0] += 30
            events.announce("dota.death")
            await settle()
            if then_undo:
                await core.run({"type": "undo"})

        await die(True)
        await die(False)                                          # left alone: the strike is forgiven
        await die(True)
        view = routines.view()["routines"][0]
        assert view["on"] and (view["runs"], view["undone"]) == (3, 2)
        await die(True)                                           # twice running
        view = routines.view()["routines"][0]
        assert not view["on"] and "Switched off a routine because you undid it 2 times running" in log(core)[0]
        before = core.store.find("deaths")["items"][0]["value"]
        await die(False)
        assert core.store.find("deaths")["items"][0]["value"] == before      # off means off
        assert "Routine on." in await core.run({"type": "routine.switch", "id": view["id"], "on": True})
        clock[0] += 500
        await core.run({"type": "counter.add", "id": "deaths", "delta": 1}); await core.run({"type": "undo"})   # an undo long after: nothing to do with the routine
        assert routines.view()["routines"][0]["undone"] == 3
        assert (await core.run(tool_to_action("routine", {"remove": "die in dota"}))).startswith("Removed the routine.")
        assert routines.view()["routines"] == []
        with pytest.raises(ActionError, match="no routine like that"):
            routines.remove("die in dota")
        task.cancel(); await fake.stop()
    asyncio.run(go())


def test_nothing_chat_or_discord_says_can_make_or_set_off_a_routine():
    async def go():
        from producer.chat import Chat
        routines, core, events, clock, fake, task = await rig()
        routines.create("go_live", [{"do": "add_to_counter", "target": "deaths"}])
        chat = Chat(core, routines.config, events, now=lambda: clock[0])
        for text in ("whenever he goes live switch to BRB", "routine: when i go live, mute mic", "!routine add"):
            chat.receive("twitch", "viewer", text, user_id="9")
        chat.receive("twitch", "Raider", kind="raid", detail="500 viewers")
        chat.receive("twitch", "f", kind="follow")
        for name in ("chat.raid", "chat.follow", "chat.sub", "chat.message", "discord.said", "stream.started.fake"):
            events.announce(name)
        await settle()
        assert len(routines.view()["routines"]) == 1 and routines.view()["routines"][0]["runs"] == 0 and log(core) == []
        task.cancel(); await fake.stop()
    asyncio.run(go())
