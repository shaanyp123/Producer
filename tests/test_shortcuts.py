"""Learned shortcuts: your own sentences, once Claude has handled them the same way twice."""
import asyncio

from producer.config import Config
from producer.shortcuts import Shortcuts

from test_brain import make, reply, text, tool


def rig(*script):
    b, core = make(*script)
    core.obs.connected = True
    b.quick = lambda: True
    b.shortcuts = Shortcuts(Config())
    core.after_undo.append(b.shortcuts.undone)
    core.store.apply({"type": "widget.create", "kind": "counter", "title": "Deaths"})
    core.store.apply({"type": "widget.create", "kind": "note", "title": "Socials", "text": "follow me"})
    return b, core


def test_the_third_time_it_runs_here_without_claude():
    async def go():
        hide = reply(tool("widget_change", widget="Socials", visible=False))
        b, core = rig(hide, hide)
        await b.handle("Socials off", "voice")
        assert b.shortcuts.view() == []                                # once is not a habit
        core.store.find("socials")["visible"] = True
        await b.handle("socials off!", "voice")                        # the same words, handled the same way
        assert [s["say"] for s in b.shortcuts.view()] == ["socials off"]
        core.store.find("socials")["visible"] = True
        did = await b.handle("Socials off", "voice")
        assert did.endswith("(your shortcut)") and not core.store.find("socials")["visible"]
        assert len(b.client.calls) == 2 and b.shortcuts.view()[0]["runs"] == 1        # the third time: no Claude, no cost
    asyncio.run(go())


def test_undoing_a_shortcut_forgets_it_for_good():
    async def go():
        hide = reply(tool("widget_change", widget="Socials", visible=False))
        b, core = rig(hide, hide, hide, hide)
        for _ in range(2):
            core.store.find("socials")["visible"] = True
            await b.handle("socials off", "voice")
        core.store.find("socials")["visible"] = True
        await b.handle("socials off", "voice")                          # runs as a shortcut
        await b.handle("undo", "voice")                                 # ...and you didn't want it
        assert b.shortcuts.view() == [] and core.store.find("socials")["visible"]
        for _ in range(2):
            await b.handle("socials off", "voice")
            core.store.find("socials")["visible"] = True
        assert b.shortcuts.view() == [] and len(b.client.calls) == 4    # back to Claude every time, and never learned again
    asyncio.run(go())


def test_what_is_never_learned():
    async def go():
        cases = {
            "hide it": reply(tool("widget_change", widget="Socials", visible=False)),             # points at something
            "go live": reply(tool("obs_request_stream", live=True)),                              # the stream
            "change the title to ranked": reply(tool("stream_title", title="ranked")),            # your Twitch channel
            "whenever i die add a death": reply(tool("routine", when="dota_death", steps=[{"do": "add_to_counter", "target": "deaths"}])),
            "remind me in five minutes to stretch": reply(tool("reminder", in_minutes=5, about="stretch")),
            "move socials to the top right": reply(tool("widget_change", widget="Socials", position="top-right")),   # moving depends on where it is
            "pause everything please now": reply(tool("pause_everything")),
            "socials off and deaths off": reply(tool("widget_change", widget="Socials", visible=False), tool("widget_change", widget="nothing", visible=False)),  # part failed
            "say something": reply(text("Hello!"), stop="end_turn"),                               # did nothing
        }
        for said, answer in cases.items():
            b, core = rig(answer, reply(stop="end_turn"), answer, reply(stop="end_turn"))
            b.quick = lambda: True
            core.helpers = type("H", (), {"remind": lambda self, m, t: "ok"})()
            core.routines = type("R", (), {"create": lambda self, *a: "ok"})()
            core.twitch = type("T", (), {"signed_in": lambda self: True, "set_title": lambda self, *a: asyncio.sleep(0, "ok")})()
            b.client.scripted_follow_ups = True
            for _ in range(2):
                await b.handle(said, "voice")
            assert b.shortcuts.view() == [], said
    asyncio.run(go())


def test_words_that_mean_different_things_at_different_times_are_left_to_claude():
    async def go():
        b, core = rig(reply(tool("counter_change", counter="Deaths", amount=1)), reply(tool("counter_change", counter="Deaths", amount=2)),
                      reply(tool("counter_change", counter="Deaths", amount=2)), reply(tool("counter_change", counter="Deaths", amount=2)))
        for _ in range(4):
            await b.handle("deaths for that fight", "voice")
        assert b.shortcuts.view() == [] and len(b.client.calls) == 4    # it differed once, so it is never trusted
    asyncio.run(go())


def test_a_shortcut_that_can_no_longer_run_goes_back_to_claude_and_is_forgotten():
    async def go():
        hide = reply(tool("widget_change", widget="Socials", visible=False))
        b, core = rig(hide, hide, reply(text("There is no Socials widget any more."), stop="end_turn"))
        for _ in range(2):
            await b.handle("socials off", "voice")
        core.store.apply({"type": "widget.remove", "id": "socials"})
        did = await b.handle("socials off", "voice")
        assert "no Socials widget" in did and len(b.client.calls) == 3 and b.shortcuts.view() == []
    asyncio.run(go())


def test_shortcuts_respect_the_switch_and_are_kept_in_your_settings(tmp_path):
    async def go():
        hide = reply(tool("widget_change", widget="Socials", visible=False))
        b, core = rig(hide, hide, hide)
        b.shortcuts = Shortcuts(Config(tmp_path / "c.json"))
        for _ in range(2):
            await b.handle("socials off", "voice")
        assert Shortcuts(Config(tmp_path / "c.json")).find("Socials off!") is not None        # still there after a restart
        b.quick = lambda: False                                         # "Handle simple requests on this PC" switched off
        await b.handle("socials off", "voice")
        assert len(b.client.calls) == 3
        b.shortcuts.forget("socials off", for_good=True)                # the Forget button
        assert b.shortcuts.find("socials off") is None
    asyncio.run(go())
