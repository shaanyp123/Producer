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
    assert out["overlayFrames"] == 2 and out["honestText"] == "HONEST 7"
    assert out["panelPost"] == 200 and out["panelHasState"] and out["overlayGotUpdate"]
    # Dragging a widget on the panel's map puts it there on the stream, to within a couple of pixels.
    assert all(abs(moved - expected) <= 3 for moved, expected in zip(out["dragMovedBy"], out["dragExpected"])), (out["dragMovedBy"], out["dragExpected"])
    # A hostile widget tried to fetch, load a picture, move the page, open the panel's connection,
    # send a command, and finally send itself to another address. Nothing got out or in.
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
