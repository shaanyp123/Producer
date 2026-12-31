"""Nothing private is shown to Claude: the scene rule and the control panel's marker."""
import asyncio

from fake_obs import FakeObs  # noqa: F401  (the stand-in OBS used by test_obs.Rig)
from producer.config import Config
from producer.core import Core
from producer.obs import ObsClient
from producer.picture import PANEL_MARKER, Thumbnail, shows_panel_marker
from producer.privacy import Privacy
from producer.state import Store
from test_obs import Rig, run

COLOURS = {"G": (57, 255, 106), "R": (255, 59, 78), "W": (242, 255, 245), ".": (5, 10, 6)}


def picture(width, height, rows):
    """A colour picture from a dict of row number -> list of (r, g, b); every other row is dark."""
    data = bytearray()
    for y in range(height):
        row = rows.get(y) or [COLOURS["."]] * width
        for r, g, b in row:
            data += bytes((r, g, b))
    return Thumbnail(width, height, bytes(width * height), bytes(data))


def strip(letters, block, lead=0, width=320, dim=1.0):
    row = [COLOURS["."]] * lead
    for letter in letters:
        row += [tuple(int(v * dim) for v in COLOURS[letter])] * block
    return (row + [COLOURS["."]] * width)[:width]


def test_the_panels_strip_is_found_whole_cut_off_small_and_dimmed():
    assert shows_panel_marker(picture(320, 180, {40: strip(PANEL_MARKER, 20, lead=30)}))        # the whole strip
    assert shows_panel_marker(picture(320, 180, {0: strip(PANEL_MARKER[4:], 12)}))               # the left part is off screen
    assert shows_panel_marker(picture(320, 180, {99: strip(PANEL_MARKER[:8], 3, lead=200)}))     # small, in a corner
    assert shows_panel_marker(picture(320, 180, {5: strip(PANEL_MARKER, 9, dim=0.55)}))          # shrunk and blended with the dark row beside it
    blended = strip(PANEL_MARKER, 10)
    for i in range(10, 120, 10):
        blended[i] = (150, 150, 90)                                                               # mixed pixels where blocks meet
    assert shows_panel_marker(picture(320, 180, {7: blended}))


def test_other_green_red_and_white_things_are_not_the_panel():
    assert not shows_panel_marker(picture(320, 180, {}))
    assert not shows_panel_marker(picture(320, 180, {3: strip("GRGRGRGRGRGR", 20)}))             # health bars, wrong order
    assert not shows_panel_marker(picture(320, 180, {3: strip(PANEL_MARKER[:5], 20)}))           # too few blocks
    uneven = strip("G", 40) + strip("RWRGWG", 6)                                                  # right order, blocks of different widths
    assert not shows_panel_marker(picture(320, 180, {3: (uneven + [COLOURS["."]] * 320)[:320]}))
    assert not shows_panel_marker(picture(320, 180, {3: strip(PANEL_MARKER, 1)}))                # too small to be sure of
    assert not shows_panel_marker(Thumbnail(4, 4, bytes(16)))                                     # no colour to go on
    assert not shows_panel_marker(None)


def test_a_scene_that_shows_a_window_or_screen_is_never_pictured_unless_you_say_so():
    async def go():
        async with Rig() as rig:
            await rig.connected()
            privacy = Privacy(rig.core, Config())
            assert rig.obs.screen_sources == [] and privacy.scene_reason() is None          # a camera and the overlay
            assert await privacy.picture(960)

            rig.fake.items["Markets"] += [
                {"sceneItemId": 3, "sourceName": "Chrome", "sceneItemEnabled": True, "inputKind": "window_capture"},
                {"sceneItemId": 4, "sourceName": "Old window", "sceneItemEnabled": False, "inputKind": "window_capture"},
            ]
            await rig.core.run({"type": "obs.scene", "scene": "Markets"})
            await rig.obs.refresh()
            assert rig.obs.screen_sources == ["Chrome"]                                      # only what is switched on
            assert "shows a window or screen (Chrome)" in privacy.scene_reason()
            before = getattr(rig.fake, "screenshots", 0)
            assert await privacy.picture(960) is None and privacy.held_back == 1
            assert getattr(rig.fake, "screenshots", 0) == before                             # the full picture was never even fetched

            privacy.set_rule("Markets", "allow")                                             # you say this scene is fine
            assert privacy.scene_reason() is None and await privacy.picture(960)
            privacy.set_rule("Markets", "auto")
            assert await privacy.picture(960) is None

            await rig.core.run({"type": "obs.scene", "scene": "Gaming"})
            await rig.obs.refresh()
            assert await privacy.picture(960)
            privacy.set_rule("Gaming", "block")                                              # and you can block any scene
            assert await privacy.picture(960) is None and "told me not to" in privacy.scene_reason()
    run(go())


def test_a_window_inside_a_scene_inside_a_scene_is_still_found():
    async def go():
        async with Rig() as rig:
            await rig.connected()
            rig.fake.items["Cam corner"] = [{"sceneItemId": 1, "sourceName": "Group A", "sceneItemEnabled": True, "isGroup": True}]
            rig.fake.items["Group A"] = [{"sceneItemId": 1, "sourceName": "Whole screen", "sceneItemEnabled": True, "inputKind": "monitor_capture"}]
            rig.fake.items["Gaming"].append({"sceneItemId": 9, "sourceName": "Cam corner", "sceneItemEnabled": True,
                                             "sourceType": "OBS_SOURCE_TYPE_SCENE"})
            await rig.core.run({"type": "obs.scene", "scene": "Gaming"})
            await rig.obs.refresh()
            assert rig.obs.screen_sources == ["Whole screen"]
            rig.fake.items["Gaming"][-1]["sourceName"] = "A scene that is gone"              # can't be checked...
            await rig.obs.refresh()
            privacy = Privacy(rig.core, Config())
            assert rig.obs.screen_sources is None and "couldn't tell" in privacy.scene_reason()  # ...so nothing is sent
            assert await privacy.picture(960) is None
    run(go())


def test_the_control_panel_on_stream_stops_pictures_and_warns_once():
    import base64

    from test_picture import make_png

    async def go():
        async with Rig() as rig:
            await rig.connected()
            privacy = Privacy(rig.core, Config())
            clean = bytearray([20, 40, 20]) * (320 * 180)
            with_panel = bytearray(clean)
            row = strip(PANEL_MARKER, 14, lead=60)
            for x, (r, g, b) in enumerate(row):
                with_panel[(50 * 320 + x) * 3:(50 * 320 + x) * 3 + 3] = bytes((r, g, b))
            rig.fake.tiny = base64.b64encode(make_png(320, 180, bytes(clean))).decode()
            assert await privacy.picture(960) and not privacy.view()["panel_on_stream"]
            rig.fake.tiny = base64.b64encode(make_png(320, 180, bytes(with_panel))).decode()
            before = getattr(rig.fake, "screenshots", 0)
            assert await privacy.picture(960) is None and await privacy.picture(960) is None
            assert getattr(rig.fake, "screenshots", 0) == before and privacy.view()["panel_on_stream"]
            warnings = [e for e in rig.core.store.log if "control panel is showing on stream" in e["did"]]
            assert len(warnings) == 1                                                        # said once, not every look
    run(go())


def test_only_the_control_panel_can_change_a_scenes_rule(tmp_path):
    from test_server import BASE, client
    c = client(tmp_path)
    r = c.post("/api/option", json={"name": "scene_pictures", "scene": "Nope", "value": "allow"})
    assert r.status_code == 400                                                              # not one of your scenes
    from producer.brain import TOOLS
    assert not any("private" in t["name"] or "picture" in t["name"] for t in TOOLS)          # nothing you can be talked into by voice
