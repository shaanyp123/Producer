"""The overlay and control panel in a real browser. Skipped where no browser is installed for tests."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent / "browser"


def test_widgets_show_a_hostile_one_reaches_nothing_and_other_websites_are_refused():
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("no browser for tests on this machine")
    import os

    result = subprocess.run(["node", str(HERE / "check.cjs")], capture_output=True, text=True, timeout=120,
                            env={**os.environ, "PRODUCER_PYTHON": sys.executable})
    out = json.loads(result.stdout.strip().splitlines()[-1])
    assert "error" not in out, out
    # Our own pages work as before.
    assert out["overlayFrames"] == 3 and out["honestText"] == "HONEST 7"
    assert out["panelErrors"] == [], out["panelErrors"]            # the control panel's own script ran without a single error
    assert out["panelPost"] == 200 and out["panelHasState"] and out["overlayGotUpdate"]
    # Dragging a widget on the panel's map puts it there on the stream, to within a couple of pixels.
    assert all(abs(moved - expected) <= 3 for moved, expected in zip(out["dragMovedBy"], out["dragExpected"])), (out["dragMovedBy"], out["dragExpected"])
    # A hostile widget tried to fetch, load a picture, move the page, open the panel's connection,
    # send a command, and finally send itself to another address. Nothing got out or in.
    # Knobs: the panel's slider resized the drawing; text arrived as text; the toggle hid the title.
    assert out["knobBefore"]["width"] == 80 and out["knobAfter"]["width"] == 200
    assert out["knobAfter"]["caption"] == "<img src=x onerror=alert(1)>" and out["imgInFrame"] == 0 and out["knobAfter"]["title"] == "none"
    # Themes: one change recoloured the overlay's own widgets and the inside of a locked frame.
    assert out["builtInBefore"] == "#39ff6a" and out["builtInAfter"] == "#5ecbff" and out["themeStatus"] == 200
    assert out["knobBefore"]["bar"] == "rgb(57, 255, 106)" and out["themeAfter"]["bar"] == "rgb(94, 203, 255)"
    assert out["badTheme"] == 400
    # The self-test's ticker question was answered by the overlay's own browser (yes or no, not "couldn't tell").
    rows = dict(out["selftestRows"])
    assert rows["TradingView's ticker loads in OBS"] in ("yes", "no"), rows
    assert rows["The overlay is open in OBS"] == "yes" and rows["The ticker's own page is being served"] == "yes"
    assert out["requestsThatReachedOutside"] == []
    assert not out["pwnedCreated"] and out["obsstudioInFrame"] == "undefined"
    # Another website cannot command Producer or listen to it.
    assert out["evil"]["ws"] == "refused" and not out["evilFormCreated"]
    # The control panel's strip is spotted however the panel ends up on stream, and nothing else is mistaken for it.
    import base64

    from producer.picture import read_png, shows_panel_marker
    assert len(out["markerShots"]) == 16
    for name, data in out["markerShots"].items():
        found = shows_panel_marker(read_png(base64.b64decode(data)))
        assert found == (not name.startswith("NOT")), name
