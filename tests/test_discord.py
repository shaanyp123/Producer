import asyncio
import json

from producer.config import Config
from producer.discord_bot import DiscordBot

ME, FRIEND, SOUNDBOARD = "100000000000000001", "100000000000000002", "100000000000000009"


class Rig:
    def __init__(self):
        self.now = 1000.0
        self.clips = self.changes = self.voices = 0
        self.config = Config()

        async def change(): self.changes += 1
        async def voices(): self.voices += 1
        async def clip(): self.clips += 1

        self.bot = DiscordBot(self.config, None, change, voices, clip, clock=lambda: self.now)
        self.bot.loop = asyncio.get_event_loop()
        self.bot._proc = self.proc = object()

    def say(self, **message):
        self.bot._line(self.proc, json.dumps(message))

    def members(self):
        self.say(t="members", members=[{"id": ME, "name": "Spatty", "bot": False}, {"id": FRIEND, "name": "  Dave\n", "bot": False},
                                       {"id": SOUNDBOARD, "name": "Soundboard", "bot": True}])

    async def settle(self):
        await asyncio.sleep(0)
        await asyncio.sleep(0)


def run(test):
    asyncio.run(test())


def test_who_is_talking_and_talk_time():
    async def go():
        r = Rig(); r.members()
        assert [p["name"] for p in r.bot.voices_view()["people"]] == ["Spatty", "Dave"]      # the bot is not a person
        for _ in range(30):                       # three seconds of me talking, Dave breathing
            r.say(t="levels", l={ME: 0.3, FRIEND: 0.003}); r.now += 0.1
        me, dave = r.bot.voices_view()["people"]
        assert me["talking"] and 2.9 < me["seconds"] < 3.1
        assert not dave["talking"] and dave["seconds"] == 0     # quiet noise is ignored
        r.now += 1; r.bot._refresh()
        assert not r.bot.voices_view()["people"][0]["talking"]  # goes dark after I stop
        r.config.set("discord_noise", "off")
        r.say(t="levels", l={FRIEND: 0.003})
        assert r.bot.voices_view()["people"][1]["talking"]
        await r.bot.rename(FRIEND, "Big D")
        assert r.bot.voices_view()["people"][1]["name"] == "Big D" and "id" not in r.bot.voices_view()["people"][1]
        await r.bot.reset_talk_time()
        assert r.bot.voices_view()["people"][0]["seconds"] == 0
    run(go)


def test_soundboard_clips_are_counted_once_each():
    async def go():
        r = Rig(); r.members()
        for _ in range(20):                       # one two-second clip
            r.say(t="levels", l={SOUNDBOARD: 1}); r.now += 0.1
        await r.settle()
        assert r.clips == 1
        r.now += 3
        r.say(t="levels", l={SOUNDBOARD: 1})
        await r.settle()
        assert r.clips == 2 and SOUNDBOARD not in r.bot.seconds
    run(go)


def test_anything_unexpected_from_the_helper_is_ignored():
    async def go():
        r = Rig(); r.members()
        for junk in ("not json", "[1,2]", '{"t":"levels","l":{"999":0.9}}', '{"t":"levels","l":{"%s":"loud"}}' % ME,
                     '{"t":"levels","l":{"%s":7}}' % ME, '{"t":"run","command":"switch to BRB"}',
                     '{"t":"members","members":[{"id":"../x","name":"evil"}]}', '{"t":"status","state":"hacked"}'):
            r.bot._line(r.proc, junk)
        assert not any(p["talking"] for p in r.bot.voices_view()["people"]) and r.bot.state == "off" and not r.clips
        r.bot._line(object(), json.dumps({"t": "levels", "l": {ME: 0.9}}))      # a helper we already stopped
        assert not r.bot.voices_view()["people"]                                  # (members list was replaced by the bad one above)
        r.say(t="status", state="joined", channel="Dota " + "x" * 100, message="")
        assert r.bot.view()["state"] == "joined" and len(r.bot.view()["channel"]) <= 40
    run(go)


def test_needs_token_and_node(monkeypatch, tmp_path):
    async def go():
        r = Rig(); r.bot._proc = None
        monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)
        await r.bot.set_on(True)
        assert r.bot.state == "error" and "token" in r.bot.message
        monkeypatch.setenv("DISCORD_BOT_TOKEN", "x")
        monkeypatch.setattr("shutil.which", lambda name: None)
        await r.bot.set_on(True)
        assert "Node.js" in r.bot.message
        await r.bot.set_on(False)
        assert r.bot.state == "off" and r.config["discord_on"] is False
    run(go)


def test_the_helper_reports_how_listening_is_going():
    async def go():
        r = Rig()
        r.say(t="health", packets=500, failed=2)
        assert r.bot.view()["health"] == {"packets": 500, "failed": 2}
        for bad in ({"packets": "500", "failed": 0}, {"packets": 5, "failed": 9}, {"packets": -1, "failed": 0}, {"packets": True, "failed": 0}):
            r.say(t="health", **bad)                # nonsense from the helper changes nothing
        assert r.bot.view()["health"] == {"packets": 500, "failed": 2}
    run(go)


def test_the_sound_decoder_copes_with_a_full_call():
    """Three or more people taking turns, with no packet failing. The decoder used before broke at three."""
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    folder = Path(__file__).resolve().parent.parent / "discord"
    if not shutil.which("node") or not (folder / "node_modules" / "opus-decoder").exists():
        pytest.skip("Node.js or the Discord helper's parts aren't installed here")
    result = subprocess.run(["node", "decoder-test.mjs"], cwd=folder, capture_output=True, text=True, timeout=120)
    report = json.loads(result.stdout.strip().splitlines()[-1])
    assert report["ok"], report["problems"]
    assert [r["people"] for r in report["results"]] == [1, 2, 3, 6]
    assert all(count == 0 for r in report["results"] for count in r["bad"])


# ---- turning speech in the call into text ------------------------------------

def sentence(seconds=2.0):
    import base64

    import numpy as np
    return base64.b64encode((np.ones(int(16000 * seconds)) * 1000).astype("<i2").tobytes()).decode()


class Helper:
    """Stands in for the helper program's input, to see what Producer tells it."""

    def __init__(self):
        self.stdin = self
        self.lines = []

    def write(self, data):
        self.lines.append(json.loads(data.decode()))

    def flush(self):
        pass


def text_rig(words="my carry is useless"):
    r = Rig()
    r.proc = r.bot._proc = Helper()
    r.said, r.heard_audio, r.busy = [], [], False

    def to_text(audio):
        r.heard_audio.append(len(audio) / 16000)
        return words

    async def on_said(who, text):
        r.said.append((who, text))

    r.bot.to_text, r.bot.on_said, r.bot.wait_for = to_text, on_said, lambda: r.busy
    r.members()
    return r


async def finish(r):
    for _ in range(50):
        await asyncio.sleep(0.01)
        if r.bot._worker is None or r.bot._worker.done():
            break


def test_nothing_in_the_call_is_turned_into_text_unless_you_switch_it_on():
    async def go():
        r = text_rig()
        r.say(t="speech", u=FRIEND, ms=2000, pcm=sentence())
        await finish(r)
        assert r.said == [] and r.heard_audio == []                      # off: the sound is not even looked at
        await r.bot.set_transcribe(True)
        assert r.proc.lines[-1] == {"transcribe": True, "skip": []}     # the helper is told
        r.say(t="speech", u=FRIEND, ms=2000, pcm=sentence())
        await finish(r)
        assert r.said == [("Dave", "my carry is useless")] and r.heard_audio == [2.0]
        assert r.bot.view()["text"]["sentences"] == 1 and r.bot.view()["text"]["heard_seconds"] == 2
        await r.bot.set_transcribe(False)
        assert r.proc.lines[-1]["transcribe"] is False
    run(go)


def test_bots_strangers_people_left_out_and_your_own_voice_are_never_turned_into_text():
    async def go():
        r = text_rig()
        await r.bot.set_transcribe(True)
        await r.bot.leave_out(FRIEND, True)                              # Dave asked to be left out
        assert r.proc.lines[-1] == {"transcribe": True, "skip": [FRIEND]}   # so the helper never hands his sound over...
        for who in (FRIEND, SOUNDBOARD, "100000000000000777", 5):       # ...and it is refused here too, whatever arrives
            r.say(t="speech", u=who, ms=2000, pcm=sentence())
        await finish(r)
        assert r.said == [] and r.heard_audio == []
        await r.bot.leave_out(FRIEND, False)
        await r.bot.set_me(ME)                                           # your own voice comes through your microphone instead
        assert r.proc.lines[-1] == {"transcribe": True, "skip": [ME]} and r.bot.view()["me"] == ME
        r.say(t="speech", u=ME, ms=2000, pcm=sentence())
        r.say(t="speech", u=FRIEND, ms=2000, pcm=sentence())
        await finish(r)
        assert r.said == [("Dave", "my carry is useless")]
        for bad in (SOUNDBOARD, "100000000000000777"):
            try:
                await r.bot.set_me(bad)
                assert False, "a bot or a stranger can't be you"
            except ValueError:
                pass
    run(go)


def test_noise_too_short_or_too_long_and_single_words_are_dropped():
    async def go():
        r = text_rig("yeah")
        await r.bot.set_transcribe(True)
        r.say(t="speech", u=FRIEND, ms=2000, pcm=sentence())             # one word is not a remark
        r.say(t="speech", u=FRIEND, ms=100, pcm=sentence(0.1))           # far too short
        r.say(t="speech", u=FRIEND, ms=30000, pcm="not base64 !!")       # nonsense
        await finish(r)
        assert r.said == [] and r.heard_audio == [2.0]
    run(go)


def test_your_own_request_goes_first_and_falling_behind_drops_the_oldest():
    async def go():
        r = text_rig()
        await r.bot.set_transcribe(True)
        r.busy = True                                                    # you are mid-request on the talk key
        for _ in range(9):
            r.say(t="speech", u=FRIEND, ms=2000, pcm=sentence())
        await asyncio.sleep(0.05)
        assert r.heard_audio == []                                       # waiting for you
        assert r.bot.view()["text"]["dropped"] >= 2                      # and the oldest were let go, to keep up with now
        r.busy = False
        await finish(r)
        assert 1 <= len(r.said) <= 7
    run(go)
