"""The end-of-stream recap: counted on this PC, holding no one's words."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from producer.brain import tool_to_action
from producer.config import Config
from producer.core import Core
from producer.events import Events
from producer.obs import ObsClient
from producer.recap import Recap
from producer.state import ActionError, Store


def rig(tmp_path):
    obs = ObsClient(port=1)
    obs.current_scene = "Starting Soon"
    core = Core(Store(), obs)
    clock = [1_800_000_000.0]
    events = Events(now=lambda: clock[0])
    recap = Recap(core, events, tmp_path / "recaps", now=lambda: clock[0])
    core.recap = recap
    return recap, core, events, clock


def a_stream(recap, core, events, clock):
    events.announce("stream.started")
    clock[0] += 5 * 60; events.announce("scene.changed", scene="Gaming")
    clock[0] += 40 * 60
    events.announce("dota.match_ended", result="win", hero="Pudge", kills=12, deaths=3, assists=9, minutes=38)
    core.clips.moments.append({"at": clock[0], "file": "clip-1.mp4", "note": "rampage"})
    events.announce("chat.follow", platform="twitch", who="NewFan")
    events.announce("chat.follow", platform="kick", who="Other")
    events.announce("chat.raid", platform="twitch", who="Raider")
    events.announce("chat.sub", platform="twitch", who="Subby")
    events.announce("warning.up", id="muted", text="You're talking but Blue Yeti is muted.")
    events.announce("warning.up", id="muted", text="You're talking but Blue Yeti is muted.")
    events.announce("warning.up", id="reminder-r1", text="Reminder: drink water")
    clock[0] += 30 * 60
    events.announce("dota.match_ended", result="loss", hero="Lina", kills=2, deaths=8, assists=4, minutes=29)
    core.store.apply({"type": "widget.create", "kind": "counter", "title": "Deaths"})
    next(w for w in core.store.widgets.values() if w["kind"] == "counter")["items"][0]["value"] = 11
    clock[0] += 15 * 60
    events.announce("stream.stopped")


def test_a_finished_stream_becomes_a_summary_saved_to_a_file(tmp_path):
    recap, core, events, clock = rig(tmp_path)
    assert recap.view() == {"live": False, "lines": [], "draft": None}
    recap.extras += [lambda: {"talk_time": {"Sam": "12m"}}, lambda: {"spent": 0.31}, lambda: 1 / 0]   # a fact that fails doesn't lose the rest
    a_stream(recap, core, events, clock)
    facts = recap.last["facts"]
    assert facts["length"] == "1h 30m" and facts["scenes"] == {"Gaming": "1h 25m", "Starting Soon": "5m"}
    assert facts["dota_record"] == "1W-1L" and facts["new_followers"] == 2 and facts["new_subs"] == 1 and facts["raids_from"] == ["Raider"]
    assert facts["clips"] == [{"at": "45m", "file": "clip-1.mp4", "note": "rampage"}]
    assert facts["warnings"] == ["You're talking but Blue Yeti is muted."]          # once, and no reminders
    assert facts["counters"] == {"Deaths": "11"} and facts["talk_time"] == {"Sam": "12m"}
    text = " ".join(recap.lines())
    assert "live for 1h 30m" in text and "Dota 1W-1L: won as Pudge (12/3/9, 38 min); lost as Lina" in text
    assert "2 new followers, 1 sub, raids from Raider." in text and "$0.31" in text
    files = list((tmp_path / "recaps").glob("*.json"))
    assert len(files) == 1 and json.loads(files[0].read_text())["facts"] == facts
    assert "A recap is in the control panel" in core.store.log[0]["did"]
    fresh = Recap(core, Events(), tmp_path / "recaps")                               # after a restart it is still there
    assert fresh.lines() == recap.lines()


def test_a_false_start_makes_no_recap_and_nothing_is_counted_while_offline(tmp_path):
    recap, core, events, clock = rig(tmp_path)
    events.announce("chat.follow", who="x")                   # not live: ignored
    events.announce("stream.stopped")
    events.announce("stream.started"); clock[0] += 60; events.announce("stream.stopped")
    assert recap.last is None and not (tmp_path / "recaps").exists()
    with pytest.raises(ActionError, match="no finished stream"):
        recap.show()


def test_trades_in_the_recap_are_percentages_only(tmp_path):
    recap, core, events, clock = rig(tmp_path)
    widget = core.store._tracker(create=True)
    widget.update(wins=1, losses=1, trades=[{"pct": 2.5, "pnl": 250.0, "size": 100, "entry": 100}, {"pct": -1.0, "pnl": -80.0, "size": 80, "entry": 100}, {"pct": None}])
    events.announce("stream.started"); clock[0] += 600; events.announce("stream.stopped")
    assert recap.last["facts"]["trades"] == {"record": "1W-1L", "results_percent": [2.5, -1.0]}
    saved = next((tmp_path / "recaps").glob("*.json")).read_text()
    assert "250" not in saved and "pnl" not in saved and "size" not in saved
    assert "Trades 1W-1L: +2.5%, -1%." in recap.lines()


class FakeClaude:
    def __init__(self, text):
        self.text, self.calls = text, []
        self.messages = SimpleNamespace(create=self.create)

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.text)], usage=None)


def test_titles_and_a_post_are_written_only_when_asked_from_the_facts_alone(tmp_path):
    async def go():
        recap, core, events, clock = rig(tmp_path)
        counted = []
        claude = FakeClaude(json.dumps({"titles": ["One", "Two", "Three", "Four"], "post": "Went 1-1 tonight.\nGG"}))
        core.recap_draft = lambda: recap.draft(claude, lambda response, feature: counted.append(feature), "claude-haiku-5-5")
        with pytest.raises(ActionError, match="no finished stream"):
            await core.run(tool_to_action("stream_recap", {"draft_titles_and_post": True}))
        a_stream(recap, core, events, clock)
        assert claude.calls == []                                                    # ending a stream sends nothing to Claude
        assert (await core.run(tool_to_action("stream_recap", {}))).startswith("Last stream: ") and claude.calls == []
        with pytest.raises(ActionError, match="never does that by itself"):
            await core.execute({"type": "recap.draft"}, automatic=True)
        await core.run(tool_to_action("stream_recap", {"draft_titles_and_post": True}))
        assert recap.view()["draft"] == {"titles": ["One", "Two", "Three"], "post": "Went 1-1 tonight. GG"} and counted == ["recap"]
        sent = claude.calls[0]["messages"][0]["content"]
        assert json.loads(sent[len("<facts>"):-len("</facts>")]) == recap.last["facts"]   # exactly the facts: nothing else goes
        assert "draft" in json.loads(next((tmp_path / "recaps").glob("*.json")).read_text())
        broken = FakeClaude("not json")
        core.recap_draft = lambda: recap.draft(broken, lambda *a: None, "m")
        with pytest.raises(ActionError, match="right shape"):
            await core.run(tool_to_action("stream_recap", {"draft_titles_and_post": True}))
        with pytest.raises(ActionError, match="API key"):
            await recap.draft(None, lambda *a: None, "m")
    asyncio.run(go())
