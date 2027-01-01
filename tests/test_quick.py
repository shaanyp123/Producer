"""Simple, unmistakable requests are handled on this PC. Anything else is left for Claude."""
import asyncio

import pytest

from producer.brain import Brain
from producer.core import Core
from producer.obs import ObsClient
from producer.quick import pick, quick_action, tidy
from producer.state import Store

from test_brain import make, reply, tool


def rig():
    obs = ObsClient(port=1)
    obs.connected = True
    obs.scenes = ["Gaming", "Just Chatting", "BRB", "Starting Soon", "Markets"]
    obs.audio = [{"name": "Desktop Audio", "muted": False}, {"name": "Blue Yeti", "muted": False}, {"name": "Discord", "muted": False}]
    obs.microphones = ["Blue Yeti"]
    core = Core(Store(), obs)
    core.store.apply({"type": "widget.create", "kind": "counter", "title": "Deaths"})
    core.store.apply({"type": "widget.create", "kind": "counter", "title": "Record", "items": ["W", "L"]})
    core.store.apply({"type": "widget.create", "kind": "timer", "title": "Break", "seconds": 300})
    return core


def ids(core):
    return {w["title"]: w["id"] for w in core.store.widgets.values()}


def test_plain_requests_are_understood_here():
    core = rig()
    w = ids(core)
    cases = {
        "Switch to gaming.": {"type": "obs.scene", "scene": "Gaming"},
        "Producer, can you please go to the BRB scene?": {"type": "obs.scene", "scene": "BRB"},
        "cut to just chatting please": {"type": "obs.scene", "scene": "Just Chatting"},
        "switch to gamin": {"type": "obs.scene", "scene": "Gaming"},                       # misheard, but close to one name only
        "switch to starting soon scene": {"type": "obs.scene", "scene": "Starting Soon"},
        "undo that": {"type": "undo"},
        "Clip that!": {"type": "obs.clip", "note": None},
        "instant replay": {"type": "obs.replay", "seconds": None, "slow": None},
        "show that again": {"type": "obs.replay", "seconds": None, "slow": None},
        "stop the replay": {"type": "obs.replay_stop"},
        "start recording": {"type": "obs.record", "active": True},
        "stop the recording": {"type": "obs.record", "active": False},
        "mute my mic": {"type": "obs.mute", "input": "Blue Yeti", "muted": True},
        "unmute discord": {"type": "obs.mute", "input": "Discord", "muted": False},
        "mute the desktop audio": {"type": "obs.mute", "input": "Desktop Audio", "muted": True},
        "add a death": {"type": "counter.add", "id": w["Deaths"], "item": 0, "delta": 1},
        "Add two deaths": {"type": "counter.add", "id": w["Deaths"], "item": 0, "delta": 2},
        "another death": {"type": "counter.add", "id": w["Deaths"], "item": 0, "delta": 1},
        "add one to the deaths counter": {"type": "counter.add", "id": w["Deaths"], "item": 0, "delta": 1},
        "minus one death": {"type": "counter.add", "id": w["Deaths"], "item": 0, "delta": -1},
        "take away 3 from deaths": {"type": "counter.add", "id": w["Deaths"], "item": 0, "delta": -3},
        "deaths plus one": {"type": "counter.add", "id": w["Deaths"], "item": 0, "delta": 1},
        "add a win": {"type": "counter.add", "id": w["Record"], "item": 0, "delta": 1},
        "one more loss": {"type": "counter.add", "id": w["Record"], "item": 1, "delta": 1},
        "plus two losses": {"type": "counter.add", "id": w["Record"], "item": 1, "delta": 2},
        "hide the deaths counter": {"type": "widget.update", "id": w["Deaths"], "visible": False},
        "show the break timer": {"type": "widget.update", "id": w["Break"], "visible": True},
        "hide the chat message": {"type": "chat.unfeature"},
        "In ten minutes remind me to check the Bracket.": {"type": "reminder.add", "minutes": 10, "text": "check the Bracket"},
        "remind me in an hour to drink water": {"type": "reminder.add", "minutes": 60, "text": "drink water"},
        "am I ready to go live?": {"type": "check.stream"},
        "run the pre-stream check": {"type": "check.stream"},
    }
    for said, expected in cases.items():
        assert quick_action(said, core) == expected, said


def test_anything_with_more_to_it_is_left_for_claude():
    core = rig()
    core.store.apply({"type": "widget.create", "kind": "counter", "title": "Kills"})
    core.store.apply({"type": "widget.create", "kind": "counter", "title": "K / D / A", "items": ["K", "D", "A"]})
    for said in (
        "switch to gaming when the match starts",          # a condition
        "switch to gaming and mute my mic",                # two things
        "switch to the other one",                         # no such scene
        "switch to chat",                                  # not close enough to be sure
        "add a deaths counter", "add a counter for deaths", "remove the deaths counter", "remove deaths",   # making and deleting
        "add a poll about dinner", "add a note saying deaths are bad", "add ten minutes to the timer",
        "add a kill",                                      # two counters could mean this: not certain
        "minus the deaths",
        "go live", "start the stream", "stop streaming", "end the stream", "start stream",                # never handled here
        "clip that and call it rampage", "mute everything", "mute the stream", "hide everything", "show deaths bigger",
        "make the deaths counter red", "undo the last three things", "remind me to drink water",
        "what scene am i on", "", "add", "x" * 200,
    ):
        assert quick_action(said, core) is None, said
    two = Core(Store(), ObsClient(port=1))
    two.obs.scenes = ["Gaming", "Gaming 2", "Game"]
    assert quick_action("switch to gamin", two) is None    # close to more than one: not certain
    assert quick_action("switch to gaming", two) == {"type": "obs.scene", "scene": "Gaming"}   # said exactly: fine
    two.obs.audio = [{"name": "Mic 1", "muted": False}, {"name": "Mic 2", "muted": False}]
    two.obs.microphones = ["Mic 1", "Mic 2"]
    assert quick_action("mute my mic", two) is None        # which one?


def test_names_are_matched_as_heard():
    assert tidy("Hey Producer, could you please switch to Gaming for me, thanks!") == "switch to gaming"
    assert pick("brb", ["BRB", "Gaming"]) == "BRB" and pick("B.R.B.", ["BRB"]) is None
    assert pick("starting son", ["Starting Soon", "Gaming"]) == "Starting Soon"
    assert pick("gam", ["Gaming"]) is None and pick("", ["Gaming"]) is None and pick("gaming", []) is None
    assert pick("market", ["Markets", "Market Close"]) == "Markets"


def test_the_fast_path_runs_before_claude_costs_nothing_and_can_be_switched_off():
    async def go():
        b, core = make()
        core.obs.scenes = ["Gaming", "BRB"]
        core.obs.connected = True
        core.store.apply({"type": "widget.create", "kind": "counter", "title": "Deaths"})
        b.quick = lambda: True
        assert await b.handle("add a death", "voice") == "Deaths: +1 → 1"
        assert b.client.calls == [] and b.cost == 0 and b.view()["quick"] == 1
        assert core.store.log[0]["heard"] == "add a death"                 # still in the Activity list, and undoable
        assert await b.handle("undo", "voice") and core.store.find("deaths")["items"][0]["value"] == 0
        assert "OBS" in await b.handle("switch to brb", "voice") and b.client.calls == []   # a failure is reported, not retried through Claude
        b.quick = lambda: False
        b.client.script = [reply(tool("counter_change", counter="Deaths", amount=1))]
        await b.handle("add a death", "voice")
        assert len(b.client.calls) == 1                                    # switched off: everything goes to Claude as before
    asyncio.run(go())


def test_with_no_api_key_or_no_internet_simple_requests_still_work():
    async def go():
        core = rig()
        b = Brain(core)                      # no key at all
        b.quick = lambda: True
        assert await b.handle("add a death", "voice") == "Deaths: +1 → 1"
        assert "API key" in await b.handle("make me a fancy scoreboard", "voice")
    asyncio.run(go())
