"""Themes and knobs: changing how widgets look without asking for a new design.

**A theme** is the six colours every widget is drawn from. Change the theme and
every widget on stream (built-in and designed) changes together, at once, for
free. There are a few ready-made ones, and you can name your own accent colour.
The default is Producer's own dark green and black.

**A knob** is one adjustable thing about a designed widget that its designer
chose to expose: the size of the flame, the bar's colour, a label, whether the
title shows. Turning a knob is instant and free. Before knobs, "make the flame
bigger" meant a whole new design (seconds, and a few cents).

Everything here is checked before it is stored: a knob can only be a number in
its range, a colour, a short piece of text, an on/off, or one of its listed
choices. A colour that would be too dark to read on stream is refused.
"""

from __future__ import annotations

import re
from typing import Any

from .state import ActionError

COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
KEY = re.compile(r"[a-z][a-z0-9_]{0,23}")
MAX_KNOBS = 8
KNOB_TYPES = ("number", "colour", "text", "toggle", "choice")

# name -> black, deep, edge, accent, second accent, text
THEMES: dict[str, dict[str, str]] = {
    "producer": {"black": "#050a06", "deep": "#0b2413", "edge": "#1f6b36", "accent": "#39ff6a", "second": "#ff3b4e", "text": "#f2fff5"},
    "crimson": {"black": "#0a0506", "deep": "#2a0b10", "edge": "#7a1f2b", "accent": "#ff4d5e", "second": "#ffd75e", "text": "#fff2f3"},
    "ice": {"black": "#05080a", "deep": "#0b1b2a", "edge": "#1f4f7a", "accent": "#5ecbff", "second": "#ff5e8a", "text": "#f2f9ff"},
    "gold": {"black": "#0a0805", "deep": "#2a1f0b", "edge": "#7a5a1f", "accent": "#ffc83d", "second": "#ff5e3d", "text": "#fffaf2"},
    "violet": {"black": "#07050a", "deep": "#170b2a", "edge": "#472a7a", "accent": "#b08cff", "second": "#ff5ec4", "text": "#f7f2ff"},
}
DEFAULT_THEME = "producer"
NAMED = {"green": "#39ff6a", "red": "#ff3b4e", "blue": "#4d9bff", "light blue": "#5ecbff", "cyan": "#3df2ff", "teal": "#2ee6c0",
         "yellow": "#ffe23d", "gold": "#ffc83d", "orange": "#ff8a3d", "pink": "#ff5ec4", "purple": "#b08cff", "violet": "#b08cff",
         "white": "#ffffff", "lime": "#b4ff3d", "magenta": "#ff3df2"}


def _rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


def brightness(colour: str) -> float:
    """How bright a colour looks, 0 (black) to 1 (white). The standard relative-luminance sum."""
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(colour)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def _mix(colour: str, towards: str, amount: float) -> str:
    return "#" + "".join(f"{round(a + (b - a) * amount):02x}" for a, b in zip(_rgb(colour), _rgb(towards)))


def colour(value: Any, what: str = "colour") -> str:
    """A colour from a name ("purple") or a code ("#b08cff"). Must be bright enough to read on a dark panel."""
    text = str(value or "").strip().lower()
    text = NAMED.get(text, text)
    if re.fullmatch(r"[0-9a-f]{6}", text):
        text = "#" + text
    if not COLOUR.fullmatch(text):
        raise ActionError(f"I don't know that {what}. Say a plain colour name like purple or gold, or give a code like #b08cff.")
    if brightness(text) < 0.18:
        raise ActionError(f"That {what} is too dark to read on stream against the dark panels. Pick a brighter one.")
    return text


def theme(preset: Any = None, accent: Any = None, second: Any = None, current: dict[str, Any] | None = None) -> dict[str, Any]:
    """Work out the theme to store: a ready-made one, optionally with your own accent colours on top."""
    out = dict(current or {"name": DEFAULT_THEME, **THEMES[DEFAULT_THEME]})
    if preset is not None:
        name = str(preset).strip().lower()
        name = {"default": "producer", "green": "producer", "red": "crimson", "blue": "ice", "purple": "violet", "yellow": "gold"}.get(name, name)
        if name not in THEMES:
            raise ActionError("The ready-made themes are " + ", ".join(THEMES) + ". Or name an accent colour of your own.")
        out = {"name": name, **THEMES[name]}
    if accent is not None:
        chosen = colour(accent, "accent colour")
        # The panel's dark shades follow the accent, so a blue accent sits on dark blue, not dark green.
        out.update(accent=chosen, edge=_mix(chosen, "#000000", 0.58), deep=_mix(chosen, "#000000", 0.86), black=_mix(chosen, "#000000", 0.965),
                   name="your own")
    if second is not None:
        out.update(second=colour(second, "second colour"), name="your own" if out.get("name") not in THEMES or accent is not None else out["name"])
    return out


def theme_variables(stored: Any) -> dict[str, str]:
    """The six CSS variables the pages use, from whatever is stored. Anything odd falls back to the default."""
    base = THEMES[DEFAULT_THEME]
    stored = stored if isinstance(stored, dict) else {}
    pick = {key: (stored.get(key) if isinstance(stored.get(key), str) and COLOUR.fullmatch(stored.get(key)) else base[key]) for key in base}
    return {"--black": pick["black"], "--green-deep": pick["deep"], "--green-edge": pick["edge"], "--green": pick["accent"],
            "--red": pick["second"], "--white": pick["text"]}


# ---- knobs ---------------------------------------------------------------------------

def clean_knobs(raw: Any) -> list[dict[str, Any]]:
    """The knobs a design declares, checked. Anything malformed is dropped rather than trusted."""
    out: list[dict[str, Any]] = []
    for knob in raw if isinstance(raw, list) else []:
        if not isinstance(knob, dict) or len(out) >= MAX_KNOBS:
            continue
        key, kind = str(knob.get("key") or ""), knob.get("type")
        if kind == "color":
            kind = "colour"
        if not KEY.fullmatch(key) or kind not in KNOB_TYPES or any(k["key"] == key for k in out):
            continue
        label = " ".join(str(knob.get("label") or key.replace("_", " ")).split())[:40]
        row: dict[str, Any] = {"key": key, "label": label, "type": kind}
        try:
            if kind == "number":
                low, high = float(knob.get("min", 0)), float(knob.get("max", 100))
                if not low < high or abs(low) > 1e6 or abs(high) > 1e6:
                    continue
                row.update(min=low, max=high, step=max(0.01, float(knob.get("step") or 1)),
                           default=min(high, max(low, float(knob.get("default", low)))))
            elif kind == "colour":
                default = str(knob.get("default") or "")
                row["default"] = default.lower() if COLOUR.fullmatch(default) else ""     # "" means "follow the theme"
            elif kind == "text":
                row["default"] = " ".join(str(knob.get("default") or "").split())[:60]
            elif kind == "toggle":
                row["default"] = bool(knob.get("default"))
            else:
                options = [" ".join(str(o).split())[:30] for o in knob.get("options") or [] if str(o).strip()][:8]
                if len(options) < 2:
                    continue
                row.update(options=options, default=knob.get("default") if knob.get("default") in options else options[0])
        except (TypeError, ValueError):
            continue
        out.append(row)
    return out


def knob_value(knob: dict[str, Any], value: Any) -> Any:
    """One knob set to one value, or a plain refusal saying what it accepts."""
    kind, label = knob["type"], knob["label"]
    if kind == "number":
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ActionError(f"“{label}” takes a number from {knob['min']:g} to {knob['max']:g}.") from None
        if number != number:
            raise ActionError(f"“{label}” takes a number from {knob['min']:g} to {knob['max']:g}.")
        return min(knob["max"], max(knob["min"], number))
    if kind == "colour":
        if str(value or "").strip().lower() in ("", "theme", "default", "auto"):
            return ""
        return colour(value)
    if kind == "text":
        return " ".join(re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", " ", str(value or "")).split())[:60]
    if kind == "toggle":
        if isinstance(value, str):
            word = value.strip().lower()
            if word in ("on", "yes", "true", "show", "1"):
                return True
            if word in ("off", "no", "false", "hide", "0"):
                return False
            raise ActionError(f"“{label}” is on or off.")
        return bool(value)
    wanted = str(value or "").strip().lower()
    for option in knob["options"]:
        if option.lower() == wanted:
            return option
    raise ActionError(f"“{label}” can be: " + ", ".join(knob["options"]) + ".")


def step(knob: dict[str, Any], current: Any, up: bool) -> float:
    """"Bigger" or "smaller" on a number knob: a sixth of its range each time."""
    span = knob["max"] - knob["min"]
    now = float(current if isinstance(current, (int, float)) else knob["default"])
    return min(knob["max"], max(knob["min"], now + (span / 6) * (1 if up else -1)))


def knob_values(knobs: list[dict[str, Any]], stored: Any) -> dict[str, Any]:
    """Every knob's current value: what you set, or its default."""
    stored = stored if isinstance(stored, dict) else {}
    return {knob["key"]: stored.get(knob["key"], knob["default"]) for knob in knobs}
