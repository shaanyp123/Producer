"""Private warnings worked out on this PC: talking while muted, lost frames, a black picture."""
import asyncio

from producer.config import Config
from producer.core import Core
from producer.events import Events
from producer.helpers import Helpers
from producer.obs import ObsClient
from producer.state import Store
from test_obs import Rig, run, wait_for
from test_picture import make_png


def rig(live=True):
    obs = ObsClient(port=1)
    obs.connected, obs.streaming, obs.current_scene = True, live, "Gaming"
    obs.microphones = ["Blue Yeti"]
    obs.audio = [{"name": "Desktop Audio", "muted": False}, {"name": "Blue Yeti", "muted": True}]
    core = Core(Store(), obs)
    clock = [1000.0]
    events = Events(now=lambda: clock[0])
    helpers = Helpers(core, Config(), events, now=lambda: clock[0])
    return helpers, obs, core, clock, events


def talk(helpers, clock, seconds, level, other=0.0):
    for _ in range(int(seconds * 20)):                    # OBS reports levels about twenty times a second
        clock[0] += 0.05
        helpers.levels({"Blue Yeti": level, "Desktop Audio": other})


def shown(helpers):
    return [a["id"] for a in helpers.view()["alerts"]]


def test_talking_while_muted_warns_once_and_goes_away_when_you_unmute_or_stop():
    h, obs, core, clock, events = rig()
    talk(h, clock, 1.0, 0.05)
    assert shown(h) == []                                 # a word or a cough is not enough
    talk(h, clock, 1.0, 0.05)
    assert shown(h) == ["muted"] and "Blue Yeti is muted in OBS" in h.alerts["muted"]["text"]
    talk(h, clock, 3.0, 0.05)
    assert len([e for e in core.store.log if "talking, but" in e["did"]]) == 1    # said once, not over and over
    talk(h, clock, 7.0, 0.0005)                           # you stopped talking
    assert shown(h) == []
    talk(h, clock, 3.0, 0.05)
    assert shown(h) == ["muted"]
    obs.audio[1]["muted"] = False                         # you unmuted
    talk(h, clock, 0.1, 0.05)
    assert shown(h) == []
    assert [e["name"] for e in events.recent] == ["warning.up", "warning.cleared", "warning.up", "warning.cleared"]


def test_no_muted_warning_for_room_noise_game_sound_or_when_not_live():
    h, obs, core, clock, _ = rig()
    talk(h, clock, 5.0, 0.001, other=0.9)                 # breathing and fan noise; the game is loud on another input
    assert shown(h) == []
    h, obs, core, clock, _ = rig(live=False)              # not streaming or recording: nobody is missing anything
    talk(h, clock, 5.0, 0.05)
    assert shown(h) == []
    h, obs, core, clock, _ = rig()
    obs.audio[0]["muted"] = True; obs.audio[1]["muted"] = False   # desktop audio muted is not "you're muted"
    talk(h, clock, 5.0, 0.05, other=0.5)
    assert shown(h) == []


def test_a_warning_can_be_snoozed_switched_off_or_kept_quiet_on_one_scene():
    h, obs, core, clock, _ = rig()
    talk(h, clock, 3.0, 0.05)
    h.snooze("muted")
    talk(h, clock, 3.0, 0.05)
    assert shown(h) == []                                 # snoozed for ten minutes
    clock[0] += 601
    talk(h, clock, 3.0, 0.05)
    assert shown(h) == ["muted"]
    obs.current_scene = "BRB"
    h.never_on_this_scene("muted")                        # talking to friends while muted on BRB is on purpose
    talk(h, clock, 3.0, 0.05)
    assert shown(h) == [] and h.view()["quiet"] == {"muted": ["BRB"]}
    obs.current_scene = "Gaming"
    talk(h, clock, 3.0, 0.05)
    assert shown(h) == ["muted"]                          # still warned everywhere else
    h.set_on("muted", False)
    talk(h, clock, 3.0, 0.05)
    assert shown(h) == [] and not h.view()["kinds"][0]["on"]


def health(obs, clock, h, seconds, **rates):
    """Advance the stream at 60 frames a second, losing the given share of frames in each way."""
    async def go():
        for _ in range(int(seconds / 2)):
            clock[0] += 2
            for part, total in (("not_sent", "sent"), ("not_encoded", "encoded"), ("not_drawn", "drawn")):
                obs.totals[total] += 120
                obs.totals[part] += 120 * rates.get(part, 0)
            await h.check()
    run(go())


def health_rig():
    h, obs, core, clock, events = rig()
    h.set_on("picture", False)
    obs.audio[1]["muted"] = False
    obs.totals = {"sent": 0, "not_sent": 0, "encoded": 0, "not_encoded": 0, "drawn": 0, "not_drawn": 0}
    obs.extra = {"reconnecting": False, "disk_mb": 500_000}

    async def read():
        return {**obs.totals, **obs.extra}

    obs.health = read
    return h, obs, core, clock


def test_lost_frames_are_blamed_on_the_right_cause_and_clear_when_it_recovers():
    h, obs, core, clock = health_rig()
    obs.totals.update(sent=500_000, not_sent=40_000)      # a long stream with old losses: the past is not held against it
    health(obs, clock, h, 20)
    assert shown(h) == []
    health(obs, clock, h, 12, not_sent=0.05)
    assert shown(h) == ["not_sent"] and "internet isn't keeping up" in h.alerts["not_sent"]["text"]
    assert "bitrate" in h.alerts["not_sent"]["fix"]
    health(obs, clock, h, 12, not_encoded=0.2)
    assert "not_encoded" in shown(h) and "20%" in h.alerts["not_encoded"]["text"]
    health(obs, clock, h, 60)                             # everything is fine again
    assert shown(h) == []
    health(obs, clock, h, 12, not_drawn=0.03)
    assert shown(h) == ["not_drawn"] and "graphics card" in h.alerts["not_drawn"]["fix"]
    health(obs, clock, h, 20, not_sent=0.004)             # a few lost frames are normal: no warning
    assert "not_sent" not in shown(h)


def test_a_new_stream_starts_the_count_again_and_reconnecting_and_a_full_drive_are_flagged():
    h, obs, core, clock = health_rig()
    health(obs, clock, h, 20)
    obs.totals = {k: 0 for k in obs.totals}               # OBS starts its counts again
    health(obs, clock, h, 6)
    assert shown(h) == []                                 # going back to zero is not a loss
    obs.extra["reconnecting"] = True
    health(obs, clock, h, 2)
    assert shown(h) == ["reconnecting"]
    obs.extra["reconnecting"] = False
    obs.recording, obs.extra["disk_mb"] = True, 1500
    health(obs, clock, h, 2)
    assert shown(h) == ["disk"] and "1.5 GB" in h.alerts["disk"]["text"]
    obs.streaming = obs.recording = False                 # the stream ended: nothing is left showing
    health(obs, clock, h, 2)
    assert shown(h) == []


def test_a_black_picture_is_flagged_after_four_seconds_and_not_a_dark_scene():
    h, obs, core, clock, _ = rig()
    h.set_on("health", False)
    obs.audio[1]["muted"] = False
    black = make_png(64, 36, bytes([2, 2, 2]) * (64 * 36))
    dark_game = bytearray([8, 10, 8]) * (64 * 36)
    for i in range(0, 600, 3):
        dark_game[i:i + 3] = b"\xc8\xc8\x9a"              # a dark scene with a few lit things in it
    obs.tiny = black

    async def thumbnail(width=64):
        return obs.tiny

    obs.thumbnail = thumbnail
    run(h.check())
    assert shown(h) == []                                 # one dark moment (a fade) is not enough
    run(h.check())
    assert shown(h) == ["black"] and "Gaming" in h.alerts["black"]["text"]
    obs.tiny = make_png(64, 36, bytes(dark_game))
    run(h.check())
    assert shown(h) == []
    obs.tiny = b"nonsense"                                # can't tell: say nothing
    run(h.check()); run(h.check()); run(h.check())
    assert shown(h) == []


def test_stream_and_scene_changes_are_announced_for_whatever_listens():
    h, obs, core, clock, events = rig(live=False)
    h.set_on("picture", False); h.set_on("health", False)
    heard = []
    events.on("stream.*", lambda e: heard.append(e["name"]))
    run(h.check())
    obs.streaming = True; run(h.check())
    obs.current_scene = "BRB"; run(h.check())
    obs.streaming = False; run(h.check())
    assert heard == ["stream.started", "stream.stopped"]
    assert [e["name"] for e in events.recent] == ["stream.started", "scene.changed", "stream.stopped"]
    assert events.recent[1]["scene"] == "BRB" and events.recent[1]["before"] == "Gaming"
    events.on("scene.changed", lambda e: 1 / 0)           # a listener that goes wrong...
    obs.current_scene = "Gaming"; run(h.check())          # ...does not stop anything else
    assert events.since(60, "scene.")[-1]["scene"] == "Gaming"


def test_obs_levels_are_read_from_before_the_mute_and_do_not_cause_a_re_read():
    async def go():
        async with Rig() as rig_:
            await rig_.connected()
            assert rig_.obs.microphones == ["Blue Yeti"]
            seen = []
            rig_.obs.on_levels = seen.append
            before = len(rig_.fake.requests)
            await rig_.fake.emit("InputVolumeMeters", {"inputs": [
                {"inputName": "Blue Yeti", "inputLevelsMul": [[0.0, 0.0, 0.25], [0.0, 0.0, 0.4]]},   # muted: zero after the fader
                {"inputName": "Desktop Audio", "inputLevelsMul": []},
                {"inputName": 5, "inputLevelsMul": "nonsense"},
            ]})
            await wait_for(lambda: seen)
            await asyncio.sleep(0.3)
            assert seen == [{"Blue Yeti": 0.4}] and len(rig_.fake.requests) == before     # nothing was re-read
    run(go())


def test_warnings_reach_the_control_panel_and_only_it_can_change_them(tmp_path):
    from test_server import client
    c = client(tmp_path)
    assert c.post("/api/option", json={"name": "warning", "value": "muted", "on": False}).status_code == 200
    assert c.post("/api/option", json={"name": "warning", "value": "nope", "on": False}).status_code == 400
    with c.websocket_connect("/ws/panel", headers={"Host": "127.0.0.1:4747", "Origin": "http://127.0.0.1:4747"}) as panel:
        helpers = panel.receive_json()["helpers"]
    assert [k["on"] for k in helpers["kinds"]] == [False, True, True] and helpers["alerts"] == []
    with c.websocket_connect("/ws/overlay", headers={"Host": "127.0.0.1:4747", "Origin": "http://127.0.0.1:4747"}) as overlay:
        assert "helpers" not in overlay.receive_json()    # warnings are private: never on the overlay


# ---- reminders and the pre-stream check ------------------------------------------

def test_a_reminder_comes_up_when_due_survives_a_restart_and_can_be_put_off_or_cancelled():
    import pytest

    from producer.brain import tool_to_action
    from producer.state import ActionError

    async def go():
        h, obs, core, clock, _ = rig(live=False)          # reminders work whether or not you're live
        core.helpers = h
        did = await core.run(tool_to_action("reminder", {"in_minutes": 10, "about": "check the bracket"}))
        assert did == "I'll remind you in 10 minutes: check the bracket"
        await core.run(tool_to_action("reminder", {"in_minutes": 90, "about": "drink water"}))
        assert [r["minutes"] for r in h.view()["reminders"]] == [10, 90]
        clock[0] += 9 * 60; await h.check()
        assert shown(h) == []
        again = Helpers(core, h.config, now=lambda: clock[0])      # Producer restarts: the reminder is still there
        clock[0] += 61; await again.check()
        alert = again.view()["alerts"][0]
        assert alert["text"] == "Reminder: check the bracket" and alert["kind"] == "reminder"
        again.snooze(alert["id"]); await again.check()
        assert shown(again) == []
        clock[0] += 601; await again.check()                       # "remind me again in ten minutes"
        assert shown(again) == [alert["id"]]
        again.done_reminder(alert["id"]); await again.check()
        assert shown(again) == [] and [r["text"] for r in again.view()["reminders"]] == ["drink water"]
        core.helpers = again
        assert await core.run(tool_to_action("reminder", {"cancel": True, "about": "water"})) == "Cancelled the reminder: drink water"
        for bad in ({"in_minutes": 0, "about": "x"}, {"in_minutes": 5000, "about": "x"}, {"in_minutes": 5, "about": ""}, {"in_minutes": "soon", "about": "x"}):
            with pytest.raises(ActionError):
                await core.run(tool_to_action("reminder", bad))
    run(go())


def test_the_pre_stream_check_says_yes_no_or_cant_tell_and_never_guesses():
    h, obs, core, clock, _ = rig(live=False)
    obs.connected = False
    assert "1 to fix (OBS is connected)" in h.pre_stream_check()
    obs.connected, obs.recording = True, False
    obs.sources = [{"id": 1, "name": "Webcam", "visible": True}]
    obs.screen_sources = ["Chrome"]
    h.extra_checks.append(lambda: ("The overlay page is open in OBS", "no", "OBS hasn't loaded the overlay."))
    said = h.pre_stream_check()
    states = {row["what"]: row["state"] for row in h.view()["checklist"]}
    assert states == {"OBS is connected": "yes", "Your microphone is live": "no", "Recording": "no",
                      "The overlay is in this scene": "unknown", "Nothing private can show": "unknown",
                      "The overlay page is open in OBS": "no"}
    assert "3 to fix" in said and "2 I couldn't tell" in said

    obs.audio[1]["muted"], obs.recording, obs.screen_sources = False, True, []
    obs.sources.append({"id": 2, "name": "Producer Overlay", "visible": True})
    h.extra_checks[:] = [lambda: ("The overlay page is open in OBS", "yes", "")]
    h.pre_stream_check()
    assert {r["what"]: r["state"] for r in h.checklist}["Your microphone is live"] == "unknown"   # unmuted, but nothing heard yet
    talk(h, clock, 0.2, 0.05)                              # you say something
    assert h.pre_stream_check() == "Pre-stream check: all 6 things look right"
    h.extra_checks.append(lambda: 1 / 0)                   # a check that goes wrong doesn't stop the others
    assert "all 6 things" in h.pre_stream_check()
    h.clear_checklist()
    assert h.view()["checklist"] == []
