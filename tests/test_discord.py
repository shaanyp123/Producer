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
