"""Clip that, and instant replay, against a stand-in OBS and a real video file."""
import asyncio

import pytest

from producer.brain import tool_to_action
from producer.clips import REPLAY_SOURCE, trim_last
from producer.state import ActionError
from test_obs import Rig, run

av = pytest.importorskip("av")      # the video library that comes with the speech-to-text


def make_video(path, seconds=12, rate=10):
    """A small real video with sound, with a key frame every second, like an OBS replay file."""
    import numpy as np

    with av.open(str(path), "w") as out:
        video = out.add_stream("mpeg4", rate=rate)
        video.width, video.height, video.pix_fmt = 160, 90, "yuv420p"
        video.gop_size = rate
        sound = out.add_stream("aac", rate=44100)
        sound.layout = "mono"
        for n in range(seconds * rate):
            picture = np.full((90, 160, 3), (n * 2) % 255, dtype=np.uint8)
            for packet in video.encode(av.VideoFrame.from_ndarray(picture, format="rgb24")):
                out.mux(packet)
        tone = (np.sin(np.arange(44100 * seconds) * 0.05) * 0.2).astype("float32").reshape(1, -1)
        for start in range(0, tone.shape[1], 1024):
            frame = av.AudioFrame.from_ndarray(tone[:, start:start + 1024], format="fltp", layout="mono")
            frame.sample_rate, frame.pts = 44100, start
            for packet in sound.encode(frame):
                out.mux(packet)
        for stream in (video, sound):
            for packet in stream.encode(None):
                out.mux(packet)
    return path


def test_the_last_part_of_a_video_is_cut_off_without_re_encoding(tmp_path):
    source = make_video(tmp_path / "Replay.mp4")
    length = trim_last(source, tmp_path / "last5.mp4", 5)
    assert 4.5 <= length <= 7                                  # five seconds, give or take the nearest key frame
    with av.open(str(tmp_path / "last5.mp4")) as made:
        assert {s.type for s in made.streams} == {"video", "audio"}
        frames = sum(1 for _ in made.decode(video=0))
        assert 40 <= frames <= 70                              # it really plays, at ten frames a second
    assert trim_last(source, tmp_path / "all.mp4", 500) >= 11.5    # asking for more than there is gives all of it


def test_clip_that_saves_the_buffer_and_marks_the_recording():
    async def go():
        async with Rig() as rig:
            await rig.connected()
            core, fake = rig.core, rig.fake
            fake.profile = {("Output", "Mode"): "Advanced", ("AdvOut", "RecRBTime"): "120"}
            fake.replay_buffer = "disabled"
            with pytest.raises(ActionError, match="switched off"):
                await core.run({"type": "obs.clip"})
            fake.replay_buffer = "off"
            with pytest.raises(ActionError, match="isn't running"):
                await core.run({"type": "obs.clip"})
            assert await core.run({"type": "obs.replay_buffer", "active": True}) == "Started the replay buffer"
            assert await core.run({"type": "obs.clip", "note": "triple kill"}) == "Clipped the last 120 seconds to Replay 1.mp4 (triple kill)"
            assert await core.run({"type": "obs.clip"}) == "Already clipped that (Replay 1.mp4)"   # saying it twice is one clip
            core.clips._last_clip = 0
            await core.run({"type": "obs.record", "active": True})
            did = await core.run({"type": "obs.clip", "note": "the comeback"})
            assert did.endswith("and marked it in the recording (the comeback)") and fake.chapters == ["the comeback"]
            assert [m["note"] for m in core.clips.moments] == ["triple kill", "the comeback"]
            fake.silent_save = True                                # OBS saves but never says so: ask it afterwards
            core.clips._last_clip = 0
            import producer.clips as clips_module
            clips_module.SAVE_WAIT = 0.2
            assert "Replay 3.mp4" in await core.run({"type": "obs.clip"})
            with pytest.raises(ActionError, match="Nothing to undo|undo"):
                await core.run({"type": "undo"}); await core.run({"type": "undo"})   # only the recording is undoable, not a clip
    run(go())


def test_instant_replay_plays_the_last_part_in_the_corner_and_never_through_your_speakers(tmp_path):
    async def go():
        async with Rig() as rig:
            await rig.connected()
            core, fake = rig.core, rig.fake
            core.clips.folder = tmp_path / "replays"
            fake.replay_buffer = "on"
            fake.replay_file = str(make_video(tmp_path / "Replay.mp4"))
            fake.profile = {("Output", "Mode"): "Simple", ("SimpleOutput", "RecRBTime"): "12"}
            did = await core.run({"type": "obs.replay", "seconds": 5})
            assert did in ("Replaying the last 5 seconds in the corner", "Replaying the last 6 seconds in the corner")
            item = next(i for i in fake.items["Just Me"] if i["sourceName"] == REPLAY_SOURCE)
            assert item["sceneItemEnabled"] and item["inputKind"] == "ffmpeg_source"
            settings = fake.inputs[REPLAY_SOURCE]
            assert settings["local_file"].startswith(str(tmp_path / "replays")) and not settings["looping"] and settings["speed_percent"] == 100
            assert fake.monitor[REPLAY_SOURCE] == "OBS_MONITORING_TYPE_NONE"           # sound to the stream only
            box = fake.transforms[item["sceneItemId"]]
            assert box["boundsWidth"] == 640 and box["positionX"] + 640 < 1920 and box["positionY"] + 360 < 1080

            await rig.fake.emit("MediaInputPlaybackEnded", {"inputName": "Some other video"})
            await asyncio.sleep(0.1)
            assert item["sceneItemEnabled"]                                             # someone else's video ending is not ours
            await rig.fake.emit("MediaInputPlaybackEnded", {"inputName": REPLAY_SOURCE})
            await asyncio.sleep(0.2)
            assert not item["sceneItemEnabled"]                                         # hidden again when it finishes

            did = await core.run({"type": "obs.replay", "seconds": 999, "slow": True})  # more than the buffer holds: the whole buffer
            assert did == "Replaying the last 12 seconds in slow motion in the corner" and fake.inputs[REPLAY_SOURCE]["speed_percent"] == 50
            assert len([i for i in fake.items["Just Me"] if i["sourceName"] == REPLAY_SOURCE]) == 1   # the same source, not a second one
            assert await core.run({"type": "obs.replay_stop"}) == "Stopped the replay" and not item["sceneItemEnabled"]

            # If OBS would play the replay through your speakers, it is not played at all.
            fake.monitor[REPLAY_SOURCE] = "OBS_MONITORING_TYPE_MONITOR_AND_OUTPUT"
            fake.monitor_locked = True
            saves = fake.saves
            with pytest.raises(ActionError, match="won't play a replay like that"):
                await core.run({"type": "obs.replay", "seconds": 5})
            assert not item["sceneItemEnabled"] and fake.saves == saves

            # Another scene gets the same source added, not a new one.
            fake.monitor_locked = False
            await core.run({"type": "obs.scene", "scene": "Gaming"})
            await rig.obs.refresh()
            await core.run({"type": "obs.replay"})
            assert any(i["sourceName"] == REPLAY_SOURCE and i["sceneItemEnabled"] for i in fake.items["Gaming"])
    run(go())


def test_the_words_map_to_the_right_actions():
    assert tool_to_action("clip_that", {"note": "ace"}) == {"type": "obs.clip", "note": "ace"}
    assert tool_to_action("instant_replay", {"seconds": 30}) == {"type": "obs.replay", "seconds": 30, "slow": None}
    assert tool_to_action("instant_replay", {"stop": True}) == {"type": "obs.replay_stop"}
    assert tool_to_action("obs_set_replay_buffer", {"running": True}) == {"type": "obs.replay_buffer", "active": True}


def test_nothing_producer_does_by_itself_is_stopped_from_clipping_but_the_stream_rule_still_holds():
    async def go():
        async with Rig() as rig:
            await rig.connected()
            rig.fake.replay_buffer = "on"
            assert "Clipped" in await rig.core.execute({"type": "obs.clip"}, automatic=True)     # saving a clip by itself is allowed
            with pytest.raises(ActionError, match="never does that by itself"):
                await rig.core.execute({"type": "obs.stream", "active": True}, automatic=True)
    run(go())
