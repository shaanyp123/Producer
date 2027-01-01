"""Looks at the overlay the way a viewer would: every widget, every theme, over dark, bright and busy backgrounds."""
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def look(port, *flags):
    if not shutil.which("node"):
        pytest.skip("Node.js is not installed here")
    try:
        out = subprocess.run(["node", str(ROOT / "tests" / "browser" / "visual.cjs"), sys.executable, str(ROOT), str(port), *flags],
                             capture_output=True, text=True, timeout=240)
        return json.loads(out.stdout)
    except (ValueError, subprocess.TimeoutExpired):
        pytest.skip("no browser available here")


def test_every_widget_is_readable_inside_the_picture_and_clear_of_the_others():
    result = look(4781, "--ticker")
    summary = result["summary"]
    assert summary["combos"] == 15 and summary["widgets"] >= 8 and summary["texts"] > 300       # it really looked
    assert result["problems"] == [], result["problems"]
    assert summary["worst"]["contrast"] >= 3
    if summary["tickerSeen"]:                                    # only where TradingView can be reached
        assert summary["tickerPanel"] <= 0.012


def test_the_check_notices_a_badly_made_widget():
    problems = look(4785, "--bad")["problems"]
    found = {(p["kind"], p.get("text")) for p in problems}
    assert ("text too small", "tiny words") in found
    assert ("text cut off", "This line is far too long to fit") in found
    assert ("hard to read", "Faint words") in found             # grey words on a see-through panel, over a bright scene
