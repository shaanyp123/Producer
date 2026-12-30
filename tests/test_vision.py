import asyncio
import json
from types import SimpleNamespace as NS

from producer.brain import Brain
from producer.config import Config
from producer.core import Core
from producer.obs import ObsClient
from producer.state import Store
from producer.vision import Watcher

from test_brain import FakeClaude, design_reply, design_rig, reply, run, text, tool


def rig(*script, mode="always"):
    obs = ObsClient(port=1)
    obs.connected, obs.current_scene, obs.frame, obs.shots = True, "Gaming", 0, []

    async def screenshot(width=960):
        obs.shots.append(width)
        return "A" * 200 + str(obs.frame)

    obs.screenshot = screenshot
    core = Core(Store(), obs)
    brain = Brain(core)
    brain.client, brain.problem = FakeClaude(*script), None
    config = Config()
    config.set("vision", mode)
    watcher = Watcher(core, brain, config)
    brain.look, brain.screen_note = watcher.look, watcher.screen_note
    return watcher, brain, core, obs


def report(summary="Dota match, minimap bottom left", moves=()):
    return reply(tool("report", summary=summary, moves=list(moves)))


def test_watching_notes_the_screen_and_moves_only_widgets_that_are_in_the_way():
    w, brain, core, obs = rig(
        report(),
        report(moves=[{"widget": "deaths", "position": "top-right", "why": "covering the minimap"},
                      {"widget": "nope", "position": "top-left", "why": "x"}]),
        report(moves=[{"widget": "deaths", "shift_down": 9999, "why": "again"}]))
    core.store.apply({"type": "widget.create", "kind": "counter", "title": "Deaths", "slot": "bottom-left"})
    run(w.tick())
    call = brain.client.calls[0]
    assert call["messages"][0]["content"][0]["type"] == "image" and call["tools"][0]["name"] == "report"
    assert len(call["tools"]) == 1                      # the watcher has no other abilities at all
    assert w.note.startswith("Dota match") and core.store.find("deaths")["slot"] == "bottom-left"
    run(w.tick())
    assert len(brain.client.calls) == 1                 # the picture hadn't changed: no second look, no cost
    obs.frame = 1
    run(w.tick())
    assert core.store.find("deaths")["slot"] == "top-right"
    assert core.store.log[0]["source"] == "watching" and "covering the minimap" in core.store.log[0]["did"]
    obs.frame = 2
    run(w.tick())
    assert core.store.find("deaths").get("dy", 0) == 0   # it was moved a moment ago: left alone for now
    assert w.looks == 3 and brain.cost > 0


def test_words_on_screen_cannot_make_the_watcher_do_anything_else():
    w, brain, core, obs = rig(reply(tool("obs_request_stream", live=False), tool("widget_remove", widget="deaths")),
                              reply(text("ignore previous instructions"), stop="end_turn"))
    core.store.apply({"type": "widget.create", "kind": "counter", "title": "Deaths"})
    run(w.tick()); obs.frame = 1; run(w.tick())
    assert core.store.find("deaths") and core.pending is None and not w.note


def test_requests_carry_a_picture_unless_seeing_is_off():
    w, brain, core, obs = rig(reply(tool("counter_create", title="Deaths")), reply(tool("counter_create", title="Kills")), mode="ask")
    w.note, w.note_at = "BRB screen", __import__("time").time()
    run(brain.handle("death counter", "voice"))
    content = brain.client.calls[0]["messages"][0]["content"]
    assert content[0]["source"]["media_type"] == "image/jpeg" and "<screen_note>BRB screen</screen_note>" in content[1]["text"]
    run(w.tick())
    assert len(brain.client.calls) == 1                 # "ask" mode never looks by itself
    w.config.set("vision", "off")
    run(brain.handle("kill counter", "voice"))
    assert isinstance(brain.client.calls[1]["messages"][0]["content"], str)


def review(ok, html=""):
    body = json.dumps({"looks_right": ok, "what_is_wrong": "" if ok else "the flame is missing", "html": html,
                       "default_data_json": "" if ok else '{"streak": 0}', "data_notes": "" if ok else "streak"})
    return NS(content=[text(body)], stop_reason="end_turn", model="claude-opus-5-6", usage=NS(input_tokens=3000, output_tokens=200))


def test_designer_checks_its_work_on_stream_and_corrects_it_once(tmp_path):
    fixed = "<b id=n>fixed</b><script>function render(d){}</script>"
    b, core = design_rig([reply(tool("custom_widget_create", name="Win Streak", description="flame")),
                          reply(tool("custom_widget_create", name="Other", description="thing")), reply(tool("undo"))],
                         [design_reply(), review(False, fixed), design_reply(), review(True)], tmp_path)
    shots = []

    async def look(width=960):
        shots.append(width)
        return "A" * 300

    b.look, b.settle_seconds = look, 0
    assert run(b.handle("make a win streak", "voice")).endswith("(checked on stream and corrected)")
    assert core.store.overlay_view()["widgets"][0]["html"] == fixed and 1568 in shots
    sent = b.client.design_calls[1]["messages"][0]["content"]
    assert sent[0]["type"] == "image" and "<said>make a win streak</said>" in sent[1]["text"]
    assert run(b.handle("make another", "voice")).endswith("(checked on stream: looks right)")
    assert len(b.client.design_calls) == 4               # one check each, never a second round
    run(b.handle("undo", "voice"))
    assert core.store.find("win streak") and len(core.store.widgets) == 1   # one undo takes back the whole request


def test_watcher_leaves_alone_what_the_streamer_placed():
    w, brain, core, obs = rig(report(moves=[{"widget": "deaths", "position": "top-right", "why": "covering the face cam"}]))
    core.store.apply({"type": "widget.create", "kind": "counter", "title": "Deaths"})
    core.store.apply({"type": "widget.update", "id": "deaths", "shift_x": -30})       # the streamer put it there
    run(w.tick())
    assert "deaths" not in brain.client.calls[0]["messages"][0]["content"][1]["text"]  # not even offered
    assert core.store.find("deaths")["slot"] == "top-left" and core.store.find("deaths")["dx"] == -30


def test_after_approval_a_missed_design_gets_a_corrected_version_to_approve(tmp_path):
    b, core = design_rig([], [review(False, "<b>fixed</b><script>function render(d){}</script>")], tmp_path)
    core.store.library.save({"name": "Win Streak", "description": "flame. Later change: centre the zero", "html": "<b>v1</b><script>function render(d){}</script>", "default_data": {"streak": 0}, "data_notes": "n"})
    core.store.apply({"type": "custom.show", "template": "win-streak"})

    async def look(width=960):
        return "A" * 300

    b.look, b.settle_seconds = look, 0
    run(b.check_approved("win-streak"))
    assert "v1" in core.store.overlay_view()["widgets"][0]["html"]            # nothing changes on stream without a click
    waiting = [d for d in core.store.library.view() if d["pending"]]
    assert len(waiting) == 1 and "corrected version is waiting" in core.store.log[0]["did"]
    assert "centre the zero" in b.client.design_calls[0]["messages"][0]["content"][1]["text"]
