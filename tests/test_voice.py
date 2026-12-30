import asyncio
from types import SimpleNamespace as NS

import numpy as np

from producer.config import Config
from producer.voice import SAMPLE_RATE, Voice, key_id, key_label


def key(name=None, vk=None, char=None):
    return NS(name=name, vk=vk, char=char)


def test_key_names():
    assert key_id(key(name="f9")) == "f9" and key_label("f9") == "F9"
    assert key_id(key(vk=65, char="a")) == "vk65" and key_label("vk65") == "A"
    assert key_label("mouse:x2") == "Mouse side button 2" and key_label(None) == "not set"
    assert key_label("scroll_lock") == "Scroll Lock" and key_label("vk97") == "Numpad 1"


class Rig:
    def __init__(self, tmp_path):
        self.heard, self.actions = [], []
        self.config = Config(tmp_path / "config.json")

        async def on_speech(text):
            self.heard.append(text)

        async def on_action(action):
            self.actions.append(action)

        async def on_change():
            pass

        self.voice = Voice(self.config, on_speech, on_action, on_change)
        self.voice.release_grace = 0  # tests release the key for real
        v = self.voice
        v._np = np
        v.hotkeys_problem = v.mic_problem = v.model_problem = None
        v.transcribe = lambda audio, quiet_filter=False: f"{len(audio) / SAMPLE_RATE:.1f}s of audio"

    def speak(self, seconds):
        for _ in range(int(seconds * 10)):
            self.voice._audio(np.full((SAMPLE_RATE // 10, 1), 0.1, dtype="float32"), SAMPLE_RATE // 10, None, None)


def test_talk_key_records_only_while_held(tmp_path):
    async def go():
        rig = Rig(tmp_path)
        v = rig.voice
        v.loop = asyncio.get_running_loop()
        v.begin_capture("talk")
        v._key_down(key(name="f9")); v._key_up(key(name="f9"))
        assert rig.config["talk_key"] == "f9" and v.capture is None and v.state == "idle"

        rig.speak(5)                      # talking with the key up: nothing is kept
        assert not v._chunks and v._pre_roll_samples <= 0.4 * SAMPLE_RATE
        v._key_down(key(name="f9"))
        assert v.state == "listening"
        v._key_down(key(name="f9"))       # keyboard auto-repeat is ignored
        rig.speak(2)
        v._key_up(key(name="f9"))
        await asyncio.sleep(0.2)
        assert rig.heard == ["2.4s of audio"] and v.state == "idle"   # 2s + the split-second lead-in
        assert not v._chunks and not v._pre_roll                        # nothing left in memory

        v._key_down(key(name="f9")); rig.speak(0.2); v._key_up(key(name="f9"))
        await asyncio.sleep(0.1)
        assert len(rig.heard) == 1        # a quick tap is not a request
        assert Config(tmp_path / "config.json")["talk_key"] == "f9"   # remembered after restart
    asyncio.run(go())


def test_counter_keys_and_esc(tmp_path):
    async def go():
        rig = Rig(tmp_path)
        v = rig.voice
        v.loop = asyncio.get_running_loop()
        v.begin_capture("counter", {"id": "deaths", "item": 0, "delta": 1})
        v._mouse_click(0, 0, NS(name="x2"), True); v._mouse_click(0, 0, NS(name="x2"), False)
        assert rig.config["counter_keys"] == {"mouse:x2": {"id": "deaths", "item": 0, "delta": 1}}
        v._mouse_click(0, 0, NS(name="left"), True)     # ordinary clicks are never hotkeys
        v._mouse_click(0, 0, NS(name="x2"), True); v._mouse_click(0, 0, NS(name="x2"), False)
        await asyncio.sleep(0.05)
        assert rig.actions == [{"type": "counter.add", "id": "deaths", "item": 0, "delta": 1}]

        v.begin_capture("talk")
        v._key_down(key(name="esc")); v._key_up(key(name="esc"))
        assert rig.config["talk_key"] is None and v.capture is None

        v.begin_capture("talk")                          # taking a counter's key moves it
        v._mouse_click(0, 0, NS(name="x2"), True); v._mouse_click(0, 0, NS(name="x2"), False)
        assert rig.config["talk_key"] == "mouse:x2" and rig.config["counter_keys"] == {}
        v.forget_widget(set())
    asyncio.run(go())


def test_background_listening_collects_sentences_only_when_switched_on(tmp_path):
    async def go():
        rig = Rig(tmp_path)
        v = rig.voice
        v.loop = asyncio.get_running_loop()
        overheard = []

        async def on_overheard(text):
            overheard.append(text)

        v.on_overheard = on_overheard
        v.transcribe = lambda audio, quiet_filter=False: f"heard {len(audio) / SAMPLE_RATE:.1f} seconds"

        def quiet(seconds):
            for _ in range(int(seconds * 10)):
                v._audio(np.full((SAMPLE_RATE // 10, 1), 0.001, dtype="float32"), SAMPLE_RATE // 10, None, None)

        rig.speak(3); quiet(1.5)
        await asyncio.sleep(0.1)
        assert overheard == [] and v._sentence is None       # no tracker: nothing collected

        v.background_on = True
        rig.speak(3); quiet(1.5)
        await asyncio.sleep(0.1)
        assert len(overheard) == 1                            # one sentence, after the pause
        rig.speak(0.2); quiet(1.5)                            # a click or cough is ignored
        await asyncio.sleep(0.1)
        assert len(overheard) == 1

        rig.config.set("talk_key", "f9")
        rig.speak(1)                                          # mid-sentence, then the talk key goes down
        v._key_down(key(name="f9")); rig.speak(1); v._key_up(key(name="f9"))
        quiet(1.5)
        await asyncio.sleep(0.2)
        assert len(overheard) == 1 and len(rig.heard) == 1    # the command is not also counted

        v.background_on = False
        rig.speak(3); quiet(1.5)
        await asyncio.sleep(0.1)
        assert len(overheard) == 1
    asyncio.run(go())


def test_a_false_key_release_does_not_end_the_request(tmp_path, monkeypatch):
    import producer.voice as voice_module
    held = {"down": True}
    monkeypatch.setattr(voice_module, "physically_down", lambda key: held["down"])

    async def go():
        rig = Rig(tmp_path)
        v = rig.voice
        v.loop = asyncio.get_running_loop()
        rig.config.set("talk_key", "f9")
        v.release_grace = 0.15
        v._key_down(key(name="f9")); rig.speak(0.5)
        assert v.state == "listening"
        v._key_up(key(name="f9"))                 # the keyboard says "released", but the key is still down
        await asyncio.sleep(0.4)
        assert v.state == "listening"
        rig.speak(1)                              # ...and what is said next is still part of the same request
        held["down"] = False                      # now it really is released
        await asyncio.sleep(0.5)
        assert v.state == "idle" and rig.heard == ["1.5s of audio"]        # one request, both halves

    asyncio.run(go())


def test_tap_to_talk_and_the_record_of_the_last_hold(tmp_path):
    async def go():
        rig = Rig(tmp_path)
        v = rig.voice
        v.loop = asyncio.get_running_loop()
        rig.config.set("talk_key", "f9")
        rig.config.set("talk_mode", "tap")
        v._key_down(key(name="f9")); v._key_up(key(name="f9"))      # tap: starts, and letting go does nothing
        rig.speak(1)
        assert v.state == "listening"
        v._key_down(key(name="f9")); v._key_up(key(name="f9"))      # second tap finishes
        await asyncio.sleep(0.2)
        assert rig.heard == ["1.0s of audio"] and v.last_hold["ended_by"] == "second tap"
        assert v.view()["last_hold"]["false_releases"] == 0

    asyncio.run(go())


def watched(tmp_path, monkeypatch, held):
    """A rig whose talk key is also checked directly, as it is on Windows, with short waits."""
    import threading

    import producer.voice as voice_module
    monkeypatch.setattr(voice_module, "physically_down", lambda k: held["down"] if k == "f9" else None)
    rig = Rig(tmp_path)
    v = rig.voice
    v.loop = asyncio.get_running_loop()
    rig.config.set("talk_key", "f9")
    v.release_grace, v.key_check, v.missed_wait = 0.1, 0.01, 0.05
    rig.restarts = 0

    def restart():
        rig.restarts += 1
        v._listeners_started = voice_module.time.monotonic()

    v._start_hotkeys = restart
    threading.Thread(target=v._watch_talk_key, daemon=True).start()
    return rig, v


def test_a_release_windows_never_reported_still_ends_the_request(tmp_path, monkeypatch):
    """The fault: if Windows stopped reporting keys mid-hold, Producer recorded until its 90 second limit."""
    held = {"down": False}

    async def go():
        rig, v = watched(tmp_path, monkeypatch, held)
        held["down"] = True
        v._key_down(key(name="f9")); rig.speak(1)        # the press is reported as usual
        await asyncio.sleep(0.2)
        assert v.state == "listening" and v.missed_keys == 0
        held["down"] = False                              # let go, but no release is ever reported
        await asyncio.sleep(0.4)
        assert v.state == "idle" and rig.heard == ["1.0s of audio"]
        assert v.missed_keys == 1 and "Windows didn't report it" in v.last_hold["ended_by"]
        assert rig.restarts == 1                          # and the key listener was started afresh
        v.key_check = 0

    asyncio.run(go())


def test_a_press_windows_never_reported_still_starts_listening(tmp_path, monkeypatch):
    held = {"down": False}

    async def go():
        rig, v = watched(tmp_path, monkeypatch, held)
        await asyncio.sleep(0.05)
        held["down"] = True                               # held down, and nothing is reported at all
        await asyncio.sleep(0.2)
        assert v.state == "listening" and v.missed_keys == 1
        rig.speak(1)
        held["down"] = False
        await asyncio.sleep(0.4)
        assert v.state == "idle" and rig.heard == ["1.0s of audio"] and v.missed_keys == 2
        v.key_check = 0

    asyncio.run(go())


def test_checking_the_key_directly_changes_nothing_when_windows_reports_it_properly(tmp_path, monkeypatch):
    held = {"down": False}

    async def go():
        rig, v = watched(tmp_path, monkeypatch, held)
        for _ in range(3):
            held["down"] = True; v._key_down(key(name="f9"))
            rig.speak(1); await asyncio.sleep(0.15)
            held["down"] = False; v._key_up(key(name="f9"))
            await asyncio.sleep(0.35)
        assert rig.heard == ["1.0s of audio"] * 3         # three requests, none doubled or cut short
        assert v.missed_keys == 0 and rig.restarts == 0
        held["down"] = True                               # while a new key is being chosen, nothing is checked
        v.capture = {"what": "talk", "action": None}
        await asyncio.sleep(0.2)
        assert v.state == "idle" and v.missed_keys == 0
        v.capture = None; held["down"] = False; v.key_check = 0

    asyncio.run(go())


def test_tap_to_talk_also_survives_unreported_keys(tmp_path, monkeypatch):
    held = {"down": False}

    async def go():
        rig, v = watched(tmp_path, monkeypatch, held)
        rig.config.set("talk_mode", "tap")
        await asyncio.sleep(0.05)
        held["down"] = True; await asyncio.sleep(0.15)    # first tap, never reported
        held["down"] = False; await asyncio.sleep(0.25)
        assert v.state == "listening"                     # started, and letting go did not stop it
        rig.speak(1)
        held["down"] = True; await asyncio.sleep(0.15)    # second tap, never reported
        held["down"] = False; await asyncio.sleep(0.3)
        assert v.state == "idle" and rig.heard == ["1.0s of audio"]
        v.key_check = 0

    asyncio.run(go())
