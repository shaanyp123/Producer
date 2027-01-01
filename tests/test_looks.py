"""Themes and knobs: a different look without a new design."""
import asyncio
import json
from types import SimpleNamespace as NS

import pytest

from producer.brain import _summary, tool_to_action
from producer.core import Core
from producer.designer import _read
from producer.looks import THEMES, brightness, clean_knobs, knob_value, theme, theme_variables
from producer.obs import ObsClient
from producer.state import ActionError, Store

KNOBS = [
    {"key": "flame_size", "label": "Flame size", "type": "number", "min": 40, "max": 160, "step": 4, "default": 80},
    {"key": "bar_colour", "label": "Bar colour", "type": "color", "default": ""},
    {"key": "caption", "label": "Caption", "type": "text", "default": "Win streak"},
    {"key": "show_title", "label": "Show title", "type": "toggle", "default": True},
    {"key": "style", "label": "Style", "type": "choice", "options": ["flat", "glow"], "default": "glow"},
]
HTML = '<div class="box"><div id="t" class="title"></div></div><script>function render(d, k) {}</script>'


def rig():
    core = Core(Store(), ObsClient(port=1))
    core.store.library.save({"name": "Streak", "description": "a streak", "html": HTML, "default_data": {"n": 0}, "data_notes": "n", "knobs": KNOBS})
    core.store.apply({"type": "custom.show", "template": "Streak"})
    return core


def widget(core):
    return core.store.overlay_view()["widgets"][0]


def test_a_design_declares_its_knobs_and_bad_ones_are_dropped_not_trusted():
    knobs = clean_knobs(KNOBS + [
        {"key": "Bad Key", "type": "number"}, {"key": "x", "type": "script"}, {"key": "flame_size", "type": "toggle"},   # bad name, bad kind, a repeat
        {"key": "n", "type": "number", "min": 5, "max": 5}, {"key": "c", "type": "choice", "options": ["only one"]}, "nonsense", None,
        {"key": "huge", "type": "number", "min": 0, "max": 1e12},
    ])
    assert [k["key"] for k in knobs] == ["flame_size", "bar_colour", "caption", "show_title", "style"]
    assert knobs[1]["type"] == "colour" and knobs[0]["default"] == 80.0
    assert len(clean_knobs([{"key": f"k{n}", "type": "toggle"} for n in range(30)])) == 8
    assert clean_knobs(None) == [] and clean_knobs("[]") == [] and clean_knobs({"key": "x"}) == []
    answer = NS(content=[NS(type="text", text=json.dumps({"html": HTML, "default_data_json": "{}", "data_notes": "x", "knobs_json": json.dumps(KNOBS)}))])
    assert [k["key"] for k in _read(answer, "Streak", "d")["knobs"]] == ["flame_size", "bar_colour", "caption", "show_title", "style"]
    for broken in ("not json", "", "{}", None):                       # a design with odd knobs is still a design
        answer = NS(content=[NS(type="text", text=json.dumps({"html": HTML, "default_data_json": "{}", "data_notes": "x", "knobs_json": broken}))])
        assert _read(answer, "Streak", "d")["knobs"] == []


def test_turning_a_knob_is_instant_checked_and_undoable():
    async def go():
        core = rig()
        assert widget(core)["knob_values"] == {"flame_size": 80.0, "bar_colour": "", "caption": "Win streak", "show_title": True, "style": "glow"}
        adjust = lambda **a: core.run(tool_to_action("custom_widget_adjust", {"widget": "streak", **a}))
        assert await adjust(knob="Flame size", value=120) == "“Streak”: Flame size is now 120"
        assert await adjust(knob="flame", value="bigger") == "“Streak”: Flame size is now 140"
        assert await adjust(knob="flame size", value=99999) == "“Streak”: Flame size is now 160"      # kept inside its range
        assert await adjust(knob="flame", value="smaller") == "“Streak”: Flame size is now 140"
        assert await adjust(knob="bar colour", value="purple") == "“Streak”: Bar colour is now #b08cff"
        assert await adjust(knob="title", value="off") == "“Streak”: Show title is now off"
        assert await adjust(knob="style", value="FLAT") == "“Streak”: Style is now flat"
        assert await adjust(knob="caption", value="  Hot\u202e streak\n<b> ") == "“Streak”: Caption is now Hot streak <b>"
        assert widget(core)["knob_values"] == {"flame_size": 140.0, "bar_colour": "#b08cff", "caption": "Hot streak <b>", "show_title": False, "style": "flat"}
        await core.run({"type": "undo"})
        assert widget(core)["knob_values"]["caption"] == "Win streak"
        assert await adjust(knob="bar colour", value="theme") == "“Streak”: Bar colour is now the theme's colour"
        assert "back to how it was designed" in await adjust(knob="flame", reset=True) and widget(core)["knob_values"]["flame_size"] == 80.0
        for bad in ({"knob": "flame", "value": "huge"}, {"knob": "bar colour", "value": "#000000"}, {"knob": "bar colour", "value": "javascript:1"},
                    {"knob": "style", "value": "neon"}, {"knob": "title", "value": "maybe"}, {"knob": "nothing like this", "value": 1},
                    {"knob": "", "value": 1}, {"knob": "s", "value": 1}):
            with pytest.raises(ActionError):
                await adjust(**bad)
        told = _summary(core.store.panel_view()["widgets"][0])["adjustable"]
        assert told[0] == {"knob": "Flame size", "now": 80.0, "from": 40.0, "to": 160.0} and told[4] == {"knob": "Style", "now": "flat", "one_of": ["flat", "glow"]}
        core.store.library.save({"name": "Plain", "html": HTML, "default_data": {}, "data_notes": ""})
        core.store.apply({"type": "custom.show", "template": "Plain"})
        with pytest.raises(ActionError, match="nothing adjustable"):
            await core.run(tool_to_action("custom_widget_adjust", {"widget": "plain", "knob": "size", "value": 2}))
    asyncio.run(go())


def test_what_you_adjusted_survives_a_redesign_and_a_restart(tmp_path):
    store = Store(tmp_path / "state.json")
    store.library.save({"name": "Streak", "html": HTML, "default_data": {"n": 0}, "data_notes": "n", "knobs": KNOBS})
    store.apply({"type": "custom.show", "template": "Streak"})
    store.apply({"type": "custom.knob", "id": "streak", "knob": "flame", "value": 100})
    store.set_theme(preset="ice")
    fewer = [k for k in KNOBS if k["key"] != "style"]
    store.replace_design("streak", {"name": "Streak", "html": HTML + "<!-- v2 -->", "default_data": {"n": 0}, "data_notes": "n", "knobs": fewer})
    view = store.overlay_view()["widgets"][0]
    assert view["knob_values"]["flame_size"] == 100.0 and "style" not in view["knob_values"]
    again = Store(tmp_path / "state.json")
    again.library = store.library
    assert again.overlay_view()["widgets"][0]["knob_values"]["flame_size"] == 100.0
    assert again.overlay_view()["theme"]["--green"] == THEMES["ice"]["accent"]


def test_a_theme_changes_every_widget_and_stays_readable():
    async def go():
        core = rig()
        default = core.store.overlay_view()["theme"]
        assert default == {"--black": "#050a06", "--green-deep": "#0b2413", "--green-edge": "#1f6b36", "--green": "#39ff6a", "--red": "#ff3b4e", "--white": "#f2fff5"}
        assert await core.run(tool_to_action("theme", {"preset": "gold"})) == "Theme is now gold"
        assert core.store.overlay_view()["theme"]["--green"] == "#ffc83d"
        did = await core.run(tool_to_action("theme", {"accent_colour": "blue"}))
        look = core.store.overlay_view()["theme"]
        assert did == "Theme is now your own (accent #4d9bff)" and look["--green"] == "#4d9bff"
        assert brightness(look["--green-deep"]) < 0.02 and brightness(look["--black"]) < 0.005      # the panels stay dark
        await core.run({"type": "undo"})
        assert core.store.overlay_view()["theme"]["--green"] == "#ffc83d"
        await core.run({"type": "undo"})
        assert core.store.overlay_view()["theme"] == default
        for bad in ({"preset": "rainbow"}, {"accent_colour": "#101010"}, {"accent_colour": "navy-ish"}, {"second_colour": "black"},
                    {"accent_colour": "red; background:url(x)"}):
            with pytest.raises(ActionError):
                await core.run(tool_to_action("theme", bad))
        assert core.store.overlay_view()["theme"] == default
        for name, colours in THEMES.items():                      # every ready-made theme: bright accents on dark panels
            assert brightness(colours["accent"]) > 0.25 and brightness(colours["second"]) > 0.2 and brightness(colours["deep"]) < 0.03, name
        for junk in (None, "x", {"accent": "red"}, {"accent": "#zzzzzz"}, {"accent": "url(x)"}):
            assert theme_variables(junk) == default                # whatever is stored, only colour codes reach a page
        assert knob_value({"type": "colour", "label": "c"}, "Gold") == "#ffc83d" and theme(preset="blue")["name"] == "ice"
    asyncio.run(go())
