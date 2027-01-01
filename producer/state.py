"""Widget state: what is on the overlay, the undo history and the activity log.

Everything here is local. Nothing in this file talks to the internet, so
widgets keep working when the connection drops.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import time
from collections import deque
from pathlib import Path
from typing import Any

from .library import MAX_DATA, Library

SLOTS = (
    "top-left",
    "top-center",
    "top-right",
    "bottom-left",
    "bottom-center",
    "bottom-right",
)
KINDS = ("counter", "timer", "poll", "goal", "note", "trades", "custom", "talking", "talktime", "ticker", "cover")
COUNTER_FEEDS = ("soundboard", "dota.record", "dota.kda")
NOTE_FEEDS = ("dota.buyback", "chat.featured", "chat.alert")
DEFAULT_SLOT = {
    "counter": "top-left",
    "timer": "top-center",
    "poll": "bottom-left",
    "goal": "bottom-center",
    "note": "bottom-right",
    "trades": "top-right",
    "custom": "top-left",
    "talking": "bottom-left",    # who is talking in the Discord call
    "talktime": "bottom-right",  # how long each person has talked
    "ticker": "bottom-center",   # TradingView's market ticker, for symbols the streamer named
    "cover": "top-left",         # a solid block over part of the picture; it is placed by its own left/top, not by a corner
}
# Covers: where each ready-made one sits on the 1920x1080 picture [left, top, width, height], and what it says.
# The sizes fit Dota's default layout; drag or resize the cover if yours differs.
COVER_PRESETS = {
    "minimap": ([0, 790, 290, 290], "MAP HIDDEN"),
    "whole_screen": ([0, 0, 1920, 1080], "BACK IN A MOMENT"),
    "queue": ([1480, 950, 440, 130], "HIDDEN"),
    "custom": ([760, 440, 400, 200], "HIDDEN"),
}
COVER_WHEN = ("always", "dota_match", "dota_draft")
MAX_UNDO = 50
MAX_LOG = 100
MAX_TITLE = 40
MAX_NOTE = 200
MAX_WATCH = 240
MAX_ITEMS = 6
MAX_TRADES = 50
MAX_TIMER = 24 * 3600


class ActionError(ValueError):
    """A request that cannot be carried out. The message is shown to the user."""


def _clean_text(value: Any, limit: int = MAX_TITLE) -> str:
    text = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    return text[:limit]


def _to_int(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ActionError(f"{name} must be a whole number.")
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        raise ActionError(f"{name} must be a whole number.") from None
    return max(-999_999, min(999_999, number))


def _to_num(value: Any, name: str, positive: bool = False) -> float:
    if isinstance(value, bool):
        raise ActionError(f"{name} must be a number.")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ActionError(f"{name} must be a number.") from None
    if not math.isfinite(number) or abs(number) > 1e12:
        raise ActionError(f"{name} must be a sensible number.")
    if positive and number <= 0:
        raise ActionError(f"{name} must be more than zero.")
    return round(number, 4)


def _labels(value: Any, name: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ActionError(f"{name} must be a list.")
    labels = [_clean_text(label) for label in value][:MAX_ITEMS]
    return [label for label in labels if label]


def timer_elapsed(widget: dict[str, Any], now: float | None = None) -> float:
    elapsed = widget["banked"]
    if widget["running"]:
        elapsed += (now or time.time()) - widget["started_at"]
    return max(0.0, elapsed)


def trade_label(trade: dict[str, Any]) -> str:
    """NVDA, NVDA short, NVDA 450C 1/17"""
    parts = [trade["ticker"]]
    if trade["kind"] in ("call", "put"):
        strike = trade.get("strike")
        letter = "C" if trade["kind"] == "call" else "P"
        parts.append(f"{strike:g}{letter}" if strike else trade["kind"].upper())
        if trade.get("expiry"):
            parts.append(trade["expiry"])
    if trade["side"] == "short":
        parts.append("short")
    return " ".join(parts)


class Store:
    def __init__(self, path: Path | None = None, library: Library | None = None) -> None:
        self.path = path
        self.library = library or Library()
        self.widgets: dict[str, dict[str, Any]] = {}
        self._undo: list[dict[str, Any]] = []
        self.log: deque[dict[str, Any]] = deque(maxlen=MAX_LOG)
        self._deleted_design: dict[str, Any] | None = None
        self.on_log = None  # set by the server: called with each new Activity line
        self.ticker_probe = 0                      # non-zero while the self-test is asking the overlay to try the ticker
        self.ticker_report: dict[str, Any] | None = None
        self.theme: dict[str, Any] | None = None   # the colours everything is drawn in; None means Producer's own
        self.rects: dict[str, list[int]] = {}  # widget id -> [left, top, width, height] on the 1920x1080 picture
        self._load()

    # ---- saving and loading -------------------------------------------------

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            widgets = data.get("widgets", {})
            if isinstance(data.get("theme"), dict):
                self.theme = data["theme"]
            if isinstance(widgets, dict):
                self.widgets = {
                    key: w for key, w in widgets.items()
                    if isinstance(w, dict) and w.get("kind") in KINDS
                }
        except (OSError, ValueError):
            # A damaged save file should never stop the stream tools starting.
            self.widgets = {}

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"widgets": self.widgets, "theme": self.theme}, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    # ---- views --------------------------------------------------------------

    def _with_design(self, widget: dict[str, Any]) -> dict[str, Any]:
        """Custom widgets are sent to the pages together with their saved design."""
        if widget["kind"] != "custom":
            return widget
        design = self.library.items.get(widget["template"], {})
        from .looks import clean_knobs, knob_values

        knobs = clean_knobs(design.get("knobs"))
        return {**widget, "html": design.get("html", ""), "data_notes": design.get("data_notes", ""),
                "earlier_looks": len(design.get("history") or []),
                "knobs": knobs, "knob_values": knob_values(knobs, widget.get("knob_values"))}

    def overlay_view(self) -> dict[str, Any]:
        """What the stream sees: visible widgets only, nothing private."""
        from .looks import theme_variables

        return {
            "type": "state",
            "widgets": [
                self._with_design(w) for w in self.widgets.values() if w.get("visible", True)
            ],
            "theme": theme_variables(self.theme),
            # Set briefly by the self-test: "load the ticker off-screen and say whether it worked".
            **({"ticker_probe": self.ticker_probe} if self.ticker_probe else {}),
        }

    def panel_view(self) -> dict[str, Any]:
        return {
            "type": "state",
            "widgets": [{k: v for k, v in self._with_design(w).items() if k != "html"} for w in self.widgets.values()],
            "saved": self.library.view(),
            "log": list(self.log),
            "undo": self._undo[-1]["label"] if self._undo else None,
            "slots": list(SLOTS),
            "theme": {"name": (self.theme or {}).get("name", "producer"), "variables": self._theme_variables()},
            # Where each visible widget is on the 1920x1080 picture, as the overlay last measured it.
            "rects": {widget_id: rect[:4] for widget_id, rect in self.rects.items() if widget_id in self.widgets},
        }

    # ---- where widgets are on screen ------------------------------------------

    def measure(self, text: str) -> None:
        """Take the overlay's report of where each widget is. Numbers only; anything else is dropped."""
        if len(text) > 20_000:
            return
        try:
            message = json.loads(text)
        except ValueError:
            return
        if isinstance(message, dict) and message.get("type") == "ticker":
            # The overlay's browser saying whether TradingView's ticker loaded. One yes or no, and the
            # number of the check it answers; nothing else is read from it.
            if isinstance(message.get("loaded"), bool) and isinstance(message.get("probe"), int):
                why = message.get("why") if isinstance(message.get("why"), str) and re.fullmatch(r"[a-z_+]{1,60}", message["why"]) else ""
                blocked = [b for b in message.get("blocked") or [] if isinstance(b, str) and re.fullmatch(r"[a-z-]{1,30} [A-Za-z0-9.:'-]{0,80}", b)][:5] \
                    if isinstance(message.get("blocked"), list) else []
                chrome = message.get("chrome") if isinstance(message.get("chrome"), int) and 0 < message["chrome"] < 1000 else 0
                errors = message.get("errors") if isinstance(message.get("errors"), int) and 0 <= message["errors"] < 1000 else 0
                self.ticker_report = {"loaded": message["loaded"], "probe": message["probe"], "at": time.time(),
                                      "why": why, "blocked": blocked, "chrome": chrome, "errors": errors}
            return
        rects = message.get("rects") if isinstance(message, dict) and message.get("type") == "rects" else None
        if not isinstance(rects, dict):
            return
        fresh = {}
        for widget_id, rect in list(rects.items())[:60]:
            if widget_id in self.widgets and isinstance(rect, list) and len(rect) in (4, 6) and all(
                isinstance(n, (int, float)) and not isinstance(n, bool) and -5000 <= n <= 5000 for n in rect
            ):
                fresh[widget_id] = [int(n) for n in rect]
        self.rects = fresh

    def on_screen(self, widget_id: str) -> dict[str, int] | None:
        rect = self.rects.get(widget_id)
        return dict(zip(("left", "top", "width", "height"), rect)) if rect else None

    # ---- activity log -------------------------------------------------------

    def add_log(self, did: str, source: str = "panel", heard: str | None = None) -> None:
        entry = {"time": time.time(), "source": source, "heard": heard, "did": did}
        self.log.appendleft(entry)
        if self.on_log:
            try:
                self.on_log(entry)
            except Exception:
                pass  # note-taking must never get in the way of an action

    # ---- actions ------------------------------------------------------------

    def apply(self, action: dict[str, Any]) -> str:
        """Carry out one widget action and return a plain-English line saying what happened."""
        if not isinstance(action, dict):
            raise ActionError("That request was not understood.")
        handler = self._handlers().get(action.get("type"))
        if handler is None:
            raise ActionError("That request was not understood.")
        before = copy.deepcopy(self.widgets)
        try:
            did = handler(action)
        except ActionError:
            self.widgets = before
            raise
        except (KeyError, TypeError, ValueError, AttributeError):
            self.widgets = before
            raise ActionError("That request was not understood.") from None
        entry = {"label": did, "widgets": before}
        if self._deleted_design:
            entry["design"], self._deleted_design = self._deleted_design, None
        self.push_undo(entry)
        self._save()
        return did

    def _handlers(self):
        return {
            "widget.create": self._create,
            "widget.update": self._update,
            "widget.remove": self._remove,
            "widget.edit": self._edit,
            "trade.edit": self._trade_edit,
            "counter.add": self._counter_add,
            "counter.set": self._counter_set,
            "counter.watch": self._counter_watch,
            "timer.control": self._timer_control,
            "poll.vote": self._poll_vote,
            "poll.open": self._poll_open,
            "goal.add": self._goal_add,
            "goal.set": self._goal_set,
            "trade.open": self._trade_open,
            "trade.close": self._trade_close,
            "trade.remove": self._trade_remove,
            "trades.settings": self._trades_settings,
            "custom.show": self._custom_show,
            "custom.knob": self._custom_knob,
            "custom.data": self._custom_data,
            "custom.forget": self._custom_forget,
        }

    # ---- undo ---------------------------------------------------------------
    # Each entry has a "label" and either "widgets" (an earlier copy of the
    # widgets to put back) or "obs" (an OBS action that reverses the change).

    def push_undo(self, entry: dict[str, Any]) -> None:
        self._undo.append(entry)
        del self._undo[:-MAX_UNDO]

    def drop_last_undo(self) -> None:
        if self._undo:
            self._undo.pop()

    def pop_undo(self) -> dict[str, Any]:
        if not self._undo:
            raise ActionError("Nothing to undo.")
        return self._undo.pop()

    def restore(self, widgets: dict[str, dict[str, Any]], design: dict[str, Any] | None = None) -> None:
        if design:
            self.library.save(design)
        self.widgets = widgets
        self._save()

    # ---- finding widgets ----------------------------------------------------

    def find(self, ref: Any, kind: str | None = None) -> dict[str, Any]:
        """Find a widget by its id or its name (upper/lower case ignored)."""
        text = str(ref or "").strip()
        pool = [w for w in self.widgets.values() if not kind or w["kind"] == kind]
        if text in self.widgets and self.widgets[text] in pool:
            return self.widgets[text]
        lowered = text.lower()
        exact = [w for w in pool if w["title"].lower() == lowered]
        if exact:
            return exact[0]
        if lowered:
            stem = lowered.rstrip("s")
            close = [w for w in pool if w["title"].lower().rstrip("s") == stem] or [
                w for w in pool if lowered in w["title"].lower()
            ]
            if len(close) == 1:
                return close[0]
        if not text and kind and len(pool) == 1:
            return pool[0]
        what = kind or "widget"
        raise ActionError(f"There is no {what} called “{text}”." if text else f"Which {what}?")

    def _widget(self, action: dict[str, Any], kind: str | None = None) -> dict[str, Any]:
        return self.find(action.get("id"), kind)

    def _new_id(self, title: str) -> str:
        base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "widget"
        candidate, n = base, 2
        while candidate in self.widgets:
            candidate, n = f"{base}-{n}", n + 1
        return candidate

    def _slot(self, value: Any) -> str:
        if value not in SLOTS:
            raise ActionError("Unknown screen position.")
        return value

    # ---- creating, changing, removing ---------------------------------------

    def _create(self, action: dict[str, Any]) -> str:
        kind = action.get("kind")
        if kind not in KINDS or kind in ("trades", "custom"):
            raise ActionError("Unknown kind of widget.")
        title = _clean_text(action.get("title"))
        if not title:
            raise ActionError(f"Give the {kind} a name.")
        widget: dict[str, Any] = {
            "id": self._new_id(title),
            "kind": kind,
            "title": title,
            "slot": self._slot(action.get("slot") or DEFAULT_SLOT[kind]),
            "visible": True,
        }
        getattr(self, f"_fill_{kind}")(widget, action)
        self.widgets[widget["id"]] = widget
        return f"Added {kind} “{title}”"

    def _fill_counter(self, widget: dict[str, Any], action: dict[str, Any]) -> None:
        labels = _labels(action.get("items"), "Counter parts")
        # One unnamed number by default; several named ones for things like W / L.
        widget["items"] = [{"label": label, "value": 0} for label in labels] or [
            {"label": "", "value": 0}
        ]
        # If set, background listening adds one whenever the streamer says
        # something matching this description.
        widget["watch"] = _clean_text(action.get("watch"), MAX_WATCH) or None
        # A feed fills the counter in by itself. "soundboard": the Discord helper adds one each time a bot
        # plays a clip in the call. "dota.record" and "dota.kda": Dota's own game data sets the numbers.
        widget["feed"] = action.get("feed") if action.get("feed") in COUNTER_FEEDS else None

    def _fill_talking(self, widget: dict[str, Any], action: dict[str, Any]) -> None:
        pass  # the names and lights come live from the Discord call, not from saved state

    _fill_talktime = _fill_talking

    def _fill_cover(self, widget: dict[str, Any], action: dict[str, Any]) -> None:
        """A solid block that hides part of the picture from viewers: the minimap, the draft, the queue timer."""
        preset = action.get("preset") if action.get("preset") in COVER_PRESETS else "custom"
        box, label = COVER_PRESETS[preset]
        widget["box"] = self._cover_box(action, list(box))
        widget["label"] = _clean_text(action.get("label"), 40) if action.get("label") is not None else label
        widget["when"] = action.get("when") if action.get("when") in COVER_WHEN else "always"
        widget["preset"] = preset
        if widget["when"] != "always":
            widget["visible"] = False      # it comes up by itself at the right moment

    @staticmethod
    def _cover_box(action: dict[str, Any], box: list[int]) -> list[int]:
        for index, (key, limit) in enumerate((("left", 1920), ("top", 1080), ("width", 1920), ("height", 1080))):
            if action.get(key) is not None:
                box[index] = max(0 if index < 2 else 20, min(limit, _to_int(action[key], key.capitalize())))
        box[2], box[3] = min(box[2], 1920 - box[0]), min(box[3], 1080 - box[1])
        if box[2] < 20 or box[3] < 20:
            raise ActionError("That cover would be off the edge of the picture.")
        return box

    def _fill_ticker(self, widget: dict[str, Any], action: dict[str, Any]) -> None:
        from .ticker import clean_symbols

        widget["symbols"] = clean_symbols(action.get("symbols"))
        if not widget["symbols"]:
            raise ActionError("Say which tickers to show, for example SPY, NVDA and AAPL.")
        if any(w["kind"] == "ticker" for w in self.widgets.values()):
            raise ActionError("There is already a market ticker. Change its symbols instead.")

    def _fill_timer(self, widget: dict[str, Any], action: dict[str, Any]) -> None:
        mode = action.get("mode", "down")
        if mode not in ("down", "up"):
            raise ActionError("A timer counts down or up.")
        duration = _to_num(action.get("seconds", 0), "Timer length")
        if mode == "down" and not 1 <= duration <= MAX_TIMER:
            raise ActionError("A countdown needs a length between 1 second and 24 hours.")
        running = bool(action.get("running", True))
        widget.update(
            mode=mode,
            duration=duration if mode == "down" else 0,
            running=running,
            started_at=time.time() if running else 0,
            banked=0.0,
        )

    def _fill_poll(self, widget: dict[str, Any], action: dict[str, Any]) -> None:
        labels = _labels(action.get("options"), "Poll options")
        if len(labels) < 2:
            raise ActionError("A poll needs at least two options.")
        widget["options"] = [{"label": label, "votes": 0} for label in labels]
        widget["open"] = True

    def _fill_goal(self, widget: dict[str, Any], action: dict[str, Any]) -> None:
        widget["target"] = _to_num(action.get("target"), "Goal target", positive=True)
        widget["current"] = _to_num(action.get("current", 0), "Goal progress")
        widget["unit"] = _clean_text(action.get("unit"), 12)

    def _fill_note(self, widget: dict[str, Any], action: dict[str, Any]) -> None:
        text = _clean_text(action.get("text"), MAX_NOTE)
        if not text:
            raise ActionError("The note needs some text.")
        widget["text"] = text
        widget["feed"] = action.get("feed") if action.get("feed") in NOTE_FEEDS else None   # e.g. buyback status from Dota

    def _update(self, action: dict[str, Any]) -> str:
        widget = self._widget(action)
        done = []
        if action.get("title") is not None:
            title = _clean_text(action["title"])
            if not title:
                raise ActionError("The name cannot be empty.")
            widget["title"] = title
            done.append(f"renamed to “{title}”")
        if action.get("slot") is not None and self._slot(action["slot"]) != widget["slot"]:
            widget["slot"] = self._slot(action["slot"])
            done.append(f"moved to {widget['slot'].replace('-', ' ')}")
        elif action.get("slot") is not None and len([k for k, v in action.items() if v is not None]) <= 3:
            raise ActionError(f"“{widget['title']}” is already in the {widget['slot'].replace('-', ' ')} spot. To push it right into the corner, place it exactly.")
        if action.get("visible") is not None:
            widget["visible"] = bool(action["visible"])
            done.append("shown" if widget["visible"] else "hidden")
        if action.get("size_percent") is not None or action.get("set_width") is not None:
            # Resize the whole widget (instant, nothing is redesigned). It grows away from its corner.
            old = widget.get("scale", 1.0)
            rect = self.rects.get(widget["id"])
            if action.get("set_width") is not None:
                if rect is None or rect[2] <= 0:
                    raise ActionError("I can't measure that widget right now. Give a size in percent instead.")
                new = old * _to_num(action["set_width"], "Width", positive=True) / rect[2]
            else:
                new = _to_num(action["size_percent"], "Size", positive=True) / 100
            widget["scale"] = new = round(max(0.25, min(5.0, new)), 3)
            if rect:
                ratio, slot = new / old, widget["slot"]
                if len(rect) == 6:  # the overlay told us the exact point it grows from
                    anchor_x, anchor_y = rect[4], rect[5]
                else:
                    anchor_x = rect[0] + (rect[2] if slot.endswith("right") else rect[2] / 2 if slot.endswith("center") else 0)
                    anchor_y = rect[1] + (rect[3] if slot.startswith("bottom") else 0)
                self.rects[widget["id"]] = [
                    round(anchor_x - (anchor_x - rect[0]) * ratio), round(anchor_y - (anchor_y - rect[1]) * ratio),
                    round(rect[2] * ratio), round(rect[3] * ratio), anchor_x, anchor_y,
                ]
            done.append(f"resized to {round(new * 100)}%")
            widget["placed_at"] = time.time()
        if action.get("reset_shift"):
            self._moved(widget, -widget.get("dx", 0), -widget.get("dy", 0))
            widget["dx"] = widget["dy"] = 0
            done.append("put back in its usual spot")
        if action.get("place_left") is not None or action.get("place_top") is not None:
            # Put the visible panel's top-left corner at an exact spot on the picture.
            rect = self.rects.get(widget["id"])
            if rect is None or action.get("slot") is not None:
                raise ActionError("I can't measure where that widget is right now. Nudge it instead.")
            move_x = _to_int(action["place_left"], "Left") - rect[0] if action.get("place_left") is not None else 0
            move_y = _to_int(action["place_top"], "Top") - rect[1] if action.get("place_top") is not None else 0
            action = {**action, "shift_x": move_x, "shift_y": move_y}
        if action.get("shift_x") is not None or action.get("shift_y") is not None:
            # A nudge, in pixels on the 1920x1080 picture, added to wherever it is now.
            before_x, before_y = widget.get("dx", 0), widget.get("dy", 0)
            widget["dx"] = self._shift(before_x + _to_int(action.get("shift_x") or 0, "Shift"), 1900)
            widget["dy"] = self._shift(before_y + _to_int(action.get("shift_y") or 0, "Shift"), 1060)
            self._moved(widget, widget["dx"] - before_x, widget["dy"] - before_y)
            rect = self.rects.get(widget["id"])
            where = f"its corner is now {rect[0]} from the left, {rect[1]} from the top" if rect else f"now {widget['dx']:+d} across, {widget['dy']:+d} down"
            done.append(f"moved ({where})")
        if (action.get("slot") is not None or action.get("shift_x") is not None or action.get("shift_y") is not None
                or action.get("reset_shift")) and action.get("by") != "watcher":
            widget["placed_at"] = time.time()  # the streamer chose this spot: the watcher leaves it alone
        if action.get("slot") is not None and "moved to" in " ".join(done):
            self.rects.pop(widget["id"], None)  # it jumped somewhere else; wait for a fresh measurement
        if widget["kind"] == "cover":
            if any(action.get(k) is not None for k in ("left", "top", "width", "height")):
                widget["box"] = self._cover_box(action, list(widget["box"]))
                widget["dx"] = widget["dy"] = 0
                widget["scale"] = 1.0
                self.rects.pop(widget["id"], None)
                done.append("now {2}x{3} at {0} from the left, {1} from the top".format(*widget["box"]))
            if action.get("label") is not None:
                widget["label"] = _clean_text(action["label"], 40)
                done.append(f"label is now “{widget['label']}”" if widget["label"] else "label removed")
            if action.get("when") in COVER_WHEN:
                widget["when"] = action["when"]
                done.append({"always": "stays up until you hide it", "dota_match": "shows by itself during a Dota match",
                             "dota_draft": "shows by itself during the Dota draft"}[action["when"]])
        if action.get("symbols") is not None and widget["kind"] == "ticker":
            from .ticker import clean_symbols

            symbols = clean_symbols(action["symbols"])
            if not symbols:
                raise ActionError("Say which tickers to show, for example SPY, NVDA and AAPL.")
            widget["symbols"] = symbols
            done.append("now showing " + ", ".join(symbols))
        if action.get("text") is not None and widget["kind"] == "note":
            text = _clean_text(action["text"], MAX_NOTE)
            if not text:
                raise ActionError("The note needs some text.")
            widget["text"] = text
            done.append("text changed")
        if not done:
            raise ActionError("Nothing to change.")
        return f"“{widget['title']}” {', '.join(done)}"

    @staticmethod
    def _shift(value: int, limit: int) -> int:
        return max(-limit, min(limit, value))

    def _moved(self, widget: dict[str, Any], by_x: int, by_y: int) -> None:
        """Keep the known on-screen spot in step until the overlay measures it again."""
        rect = self.rects.get(widget["id"])
        if rect:
            self.rects[widget["id"]] = [rect[0] + by_x, rect[1] + by_y, rect[2], rect[3]] + [
                value + by for value, by in zip(rect[4:6], (by_x, by_y))
            ]

    def _edit(self, action: dict[str, Any]) -> str:
        """Change a widget's details directly (the control panel's Edit form)."""
        widget = self._widget(action)
        kind = widget["kind"]
        old_x, old_y = widget.get("dx", 0), widget.get("dy", 0)
        if action.get("dx") is not None:
            widget["dx"] = self._shift(_to_int(action["dx"], "Shift"), 1900)
        if action.get("dy") is not None:
            widget["dy"] = self._shift(_to_int(action["dy"], "Shift"), 1060)
        if action.get("scale") is not None:
            widget["scale"] = round(max(0.25, min(5.0, _to_num(action["scale"], "Size", positive=True) / 100)), 3)
            self.rects.pop(widget["id"], None)
        if (widget.get("dx", 0), widget.get("dy", 0)) != (old_x, old_y):
            self._moved(widget, widget.get("dx", 0) - old_x, widget.get("dy", 0) - old_y)
            widget["placed_at"] = time.time()
        if action.get("title") is not None:
            title = _clean_text(action["title"])
            if not title:
                raise ActionError("The name cannot be empty.")
            widget["title"] = title
        if kind == "counter":
            if action.get("items") is not None:
                rows = action["items"]
                if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ITEMS:
                    raise ActionError(f"A counter has between 1 and {MAX_ITEMS} parts.")
                widget["items"] = [
                    {"label": _clean_text(row.get("label")), "value": _to_int(row.get("value", 0), "Value")} for row in rows
                ]
            if action.get("watch") is not None:
                widget["watch"] = _clean_text(action["watch"], MAX_WATCH) or None
        elif kind == "timer":
            if action.get("seconds") is not None:
                seconds = _to_num(action["seconds"], "Timer length")
                if widget["mode"] == "down":
                    if not 1 <= seconds <= MAX_TIMER:
                        raise ActionError("A countdown needs a length between 1 second and 24 hours.")
                    widget["duration"] = seconds
                    widget.update(banked=0.0, started_at=time.time())  # the new length starts now
                else:
                    widget.update(banked=max(0.0, seconds), started_at=time.time())
        elif kind == "poll":
            if action.get("options") is not None:
                rows = action["options"]
                if not isinstance(rows, list) or not 2 <= len(rows) <= MAX_ITEMS:
                    raise ActionError(f"A poll has between 2 and {MAX_ITEMS} options.")
                options = [
                    {"label": _clean_text(row.get("label")), "votes": max(0, _to_int(row.get("votes", 0), "Votes"))} for row in rows
                ]
                if any(not option["label"] for option in options):
                    raise ActionError("Every poll option needs a name.")
                widget["options"] = options
        elif kind == "goal":
            if action.get("current") is not None:
                widget["current"] = _to_num(action["current"], "Progress")
            if action.get("target") is not None:
                widget["target"] = _to_num(action["target"], "Goal target", positive=True)
            if action.get("unit") is not None:
                widget["unit"] = _clean_text(action["unit"], 12)
        elif kind == "note":
            if action.get("text") is not None:
                text = _clean_text(action["text"], MAX_NOTE)
                if not text:
                    raise ActionError("The note needs some text.")
                widget["text"] = text
        return f"Edited “{widget['title']}”"

    def _trade_edit(self, action: dict[str, Any]) -> str:
        tracker = self._tracker()
        wanted = _to_int(action.get("trade"), "Trade")
        trade = next((t for t in tracker["trades"] if t["id"] == wanted), None)
        if trade is None:
            raise ActionError("That trade no longer exists.")
        if action.get("entry") is not None:
            trade["entry"] = _to_num(action["entry"], "Entry price", positive=True)
        if "exit" in action:
            trade["exit"] = None if action["exit"] in (None, "") else _to_num(action["exit"], "Exit price")
            if trade["exit"] is not None and trade["exit"] < 0:
                raise ActionError("Exit price cannot be negative.")
        if action.get("quantity") is not None:
            trade["quantity"] = _to_num(action["quantity"], "Quantity", positive=True)
        self._score(tracker)
        return f"Edited trade {trade['label']}"

    def _remove(self, action: dict[str, Any]) -> str:
        widget = self._widget(action)
        del self.widgets[widget["id"]]
        return f"Removed “{widget['title']}”"

    # ---- counter ------------------------------------------------------------

    def _item(self, widget: dict[str, Any], action: dict[str, Any], key: str = "items") -> dict[str, Any]:
        """Pick a counter part or poll option by position or by label."""
        ref = action.get("item", 0)
        rows = widget[key]
        if isinstance(ref, str) and not ref.strip().lstrip("-").isdigit():
            lowered = ref.strip().lower()
            for row in rows:
                label = row["label"].lower()
                if label == lowered or (lowered and label.startswith(lowered)) or (
                    label and lowered.startswith(label)
                ):
                    return row
            if not lowered and len(rows) == 1:
                return rows[0]
            raise ActionError(f"“{widget['title']}” has no part called “{ref}”.")
        index = _to_int(ref, "Part")
        if not 0 <= index < len(rows):
            raise ActionError("That part does not exist.")
        return rows[index]

    @staticmethod
    def _name(widget: dict[str, Any], item: dict[str, Any]) -> str:
        return f"{widget['title']} {item['label']}".strip()

    def _counter_add(self, action: dict[str, Any]) -> str:
        widget = self._widget(action, "counter")
        item = self._item(widget, action)
        delta = _to_int(action.get("delta", 1), "Amount")
        item["value"] = max(-999_999, min(999_999, item["value"] + delta))
        return f"{self._name(widget, item)}: {delta:+d} → {item['value']}"

    def _counter_set(self, action: dict[str, Any]) -> str:
        widget = self._widget(action, "counter")
        item = self._item(widget, action)
        item["value"] = _to_int(action.get("value"), "Value")
        return f"{self._name(widget, item)} set to {item['value']}"

    def _counter_watch(self, action: dict[str, Any]) -> str:
        widget = self._widget(action, "counter")
        watch = _clean_text(action.get("watch"), MAX_WATCH) or None
        if not watch and not widget.get("watch"):
            raise ActionError(f"“{widget['title']}” isn't listening for anything.")
        widget["watch"] = watch
        if watch:
            return f"“{widget['title']}” now listens for: {watch}"
        return f"“{widget['title']}” stopped listening"

    def watched(self) -> dict[str, dict[str, Any]]:
        """Counters that background listening is allowed to add to."""
        return {
            w["id"]: w for w in self.widgets.values() if w["kind"] == "counter" and w.get("watch")
        }

    def fed_by(self, feed: str) -> list[str]:
        """Counters that a data feed (the soundboard bot, Dota's game data) is allowed to fill in."""
        return [w["id"] for w in self.widgets.values() if w["kind"] == "counter" and w.get("feed") == feed]

    # What a data feed may do: put numbers in the counters, or text in the notes, that were made
    # for it. Nothing else. These don't go in the Undo list, so "undo" still undoes what you did.

    def feed_numbers(self, feed: str, values: list[int]) -> bool:
        changed = False
        for widget_id in self.fed_by(feed):
            for item, value in zip(self.widgets[widget_id]["items"], values):
                value = max(-999_999, min(999_999, int(value)))
                if item["value"] != value:
                    item["value"], changed = value, True
        if changed:
            self._save()
        return changed

    def feed_add(self, feed: str, part: int, amount: int = 1) -> bool:
        changed = False
        for widget_id in self.fed_by(feed):
            items = self.widgets[widget_id]["items"]
            if 0 <= part < len(items):
                items[part]["value"] = max(-999_999, min(999_999, items[part]["value"] + amount))
                changed = True
        if changed:
            self._save()
        return changed

    def feed_text(self, feed: str, text: str) -> bool:
        text = _clean_text(text, MAX_NOTE)
        changed = False
        for widget in self.widgets.values():
            if widget["kind"] == "note" and widget.get("feed") == feed and text and widget.get("text") != text:
                widget["text"], changed = text, True
        if changed:
            self._save()
        return changed

    def feed_note(self, feed: str, title: Any, text: Any, visible: bool | None = None) -> bool:
        """Set the heading, text and visibility of the note made for a feed (a featured chat message, an alert)."""
        changed = False
        for widget in self.widgets.values():
            if widget["kind"] != "note" or widget.get("feed") != feed:
                continue
            if title is not None:
                widget["title"] = _clean_text(title) or widget["title"]
            if text is not None:
                widget["text"] = _clean_text(text, MAX_NOTE) or widget["text"]
            if visible is not None:
                widget["visible"] = bool(visible)
            changed = True
        if changed:
            self._save()
        return changed

    def poll_feed(self, widget_id: str, add: int | None = None, take: int | None = None) -> bool:
        """A vote from chat: one added to an option, and one taken off the option that person chose before."""
        widget = self.widgets.get(widget_id)
        if not widget or widget["kind"] != "poll" or not widget.get("open"):
            return False
        options = widget["options"]
        if take is not None and 0 <= take < len(options):
            options[take]["votes"] = max(0, options[take]["votes"] - 1)
        if add is not None and 0 <= add < len(options):
            options[add]["votes"] = min(999_999, options[add]["votes"] + 1)
        self._save()
        return True

    def has_feed(self, feed: str) -> bool:
        return any(w.get("feed") == feed for w in self.widgets.values())

    # ---- timer --------------------------------------------------------------

    def _timer_control(self, action: dict[str, Any]) -> str:
        widget = self._widget(action, "timer")
        op, now, title = action.get("op"), time.time(), widget["title"]
        if op == "pause":
            if not widget["running"]:
                raise ActionError(f"“{title}” is already paused.")
            widget.update(banked=timer_elapsed(widget, now), running=False)
            return f"Paused “{title}”"
        if op in ("start", "resume"):
            if widget["running"]:
                raise ActionError(f"“{title}” is already running.")
            widget.update(running=True, started_at=now)
            return f"Started “{title}”"
        if op == "reset":
            widget.update(banked=0.0, started_at=now)
            return f"Reset “{title}”"
        if op == "add":
            seconds = _to_num(action.get("seconds"), "Seconds")
            if widget["mode"] == "down":
                widget["duration"] = max(1, min(MAX_TIMER, widget["duration"] + seconds))
            else:
                widget["banked"] += seconds
            return f"“{title}”: {seconds:+g} seconds"
        raise ActionError("A timer can be paused, started, reset or have time added.")

    # ---- poll ---------------------------------------------------------------

    def _poll_vote(self, action: dict[str, Any]) -> str:
        widget = self._widget(action, "poll")
        option = self._item(widget, action, key="options")
        votes = _to_int(action.get("votes", 1), "Votes")
        option["votes"] = max(0, min(999_999, option["votes"] + votes))
        return f"Poll “{widget['title']}”: {option['label']} {votes:+d} → {option['votes']}"

    def _poll_open(self, action: dict[str, Any]) -> str:
        widget = self._widget(action, "poll")
        widget["open"] = bool(action.get("open"))
        return f"{'Reopened' if widget['open'] else 'Closed'} poll “{widget['title']}”"

    # ---- goal ---------------------------------------------------------------

    def _goal_add(self, action: dict[str, Any]) -> str:
        widget = self._widget(action, "goal")
        widget["current"] = round(widget["current"] + _to_num(action.get("delta", 1), "Amount"), 4)
        return f"Goal “{widget['title']}”: {widget['current']:g} of {widget['target']:g}"

    def _goal_set(self, action: dict[str, Any]) -> str:
        widget = self._widget(action, "goal")
        if action.get("value") is not None:
            widget["current"] = _to_num(action["value"], "Progress")
        if action.get("target") is not None:
            widget["target"] = _to_num(action["target"], "Goal target", positive=True)
        return f"Goal “{widget['title']}”: {widget['current']:g} of {widget['target']:g}"

    # ---- trades -------------------------------------------------------------
    # Trades are only ever what the streamer says out loud or types in.
    # Nothing here connects to a brokerage.

    def _tracker(self, create: bool = False) -> dict[str, Any]:
        for widget in self.widgets.values():
            if widget["kind"] == "trades":
                return widget
        if not create:
            raise ActionError("There are no trades yet.")
        widget = {
            "id": self._new_id("trades"),
            "kind": "trades",
            "title": "Trades",
            "slot": DEFAULT_SLOT["trades"],
            "visible": True,
            "show_dollars": False,
            "next_id": 1,
            "trades": [],
            "wins": 0,
            "losses": 0,
        }
        self.widgets[widget["id"]] = widget
        return widget

    @staticmethod
    def _score(tracker: dict[str, Any]) -> None:
        """Work out percent, dollars and the win-loss record from entry and exit."""
        wins = losses = 0
        for trade in tracker["trades"]:
            trade["label"] = trade_label(trade)
            if trade.get("exit") is None:
                trade["pct"] = trade["pnl"] = None
                continue
            direction = -1 if trade["side"] == "short" else 1
            move = (trade["exit"] - trade["entry"]) * direction
            multiplier = 100 if trade["kind"] in ("call", "put") else 1
            trade["pct"] = round(move / trade["entry"] * 100, 1)
            trade["pnl"] = round(move * trade["quantity"] * multiplier, 2)
            wins += trade["pct"] > 0
            losses += trade["pct"] < 0
        tracker["wins"], tracker["losses"] = wins, losses

    def _trade_open(self, action: dict[str, Any]) -> str:
        ticker = re.sub(r"[^A-Z0-9.]", "", str(action.get("ticker") or "").upper())[:8]
        if not ticker:
            raise ActionError("Which ticker?")
        kind = action.get("kind") or "stock"
        if kind not in ("stock", "call", "put"):
            raise ActionError("A trade is a stock, a call or a put.")
        side = action.get("side") or "long"
        if side not in ("long", "short"):
            raise ActionError("A trade is long or short.")
        trade = {
            "ticker": ticker,
            "kind": kind,
            "side": side,
            "entry": _to_num(action.get("entry"), "Entry price", positive=True),
            "exit": None,
            "quantity": _to_num(action.get("quantity") or 1, "Quantity", positive=True),
            "strike": None,
            "expiry": "",
        }
        if kind != "stock":
            if action.get("strike") is not None:
                trade["strike"] = _to_num(action["strike"], "Strike", positive=True)
            trade["expiry"] = _clean_text(action.get("expiry"), 10)
        if action.get("exit") is not None:
            trade["exit"] = _to_num(action["exit"], "Exit price")
        tracker = self._tracker(create=True)
        trade["id"] = tracker["next_id"]
        tracker["next_id"] += 1
        tracker["trades"].append(trade)
        del tracker["trades"][:-MAX_TRADES]
        self._score(tracker)
        return f"Opened {trade['label']} at {trade['entry']:g}" + self._result(trade)

    @staticmethod
    def _result(trade: dict[str, Any]) -> str:
        if trade["pct"] is None:
            return ""
        return f", out at {trade['exit']:g} ({trade['pct']:+.1f}%)"

    def _pick_trade(self, tracker: dict[str, Any], action: dict[str, Any], open_only: bool) -> dict[str, Any]:
        trades = tracker["trades"]
        if action.get("trade") is not None:
            wanted = _to_int(action["trade"], "Trade")
            found = [t for t in trades if t["id"] == wanted]
        else:
            ticker = str(action.get("ticker") or "").upper().strip()
            found = [t for t in trades if not ticker or t["ticker"] == ticker]
            if open_only:
                found = [t for t in found if t["exit"] is None]
            if action.get("kind"):
                found = [t for t in found if t["kind"] == action["kind"]] or found
        if not found:
            raise ActionError("No matching " + ("open trade." if open_only else "trade."))
        return found[-1]  # the most recent one

    def _trade_close(self, action: dict[str, Any]) -> str:
        tracker = self._tracker()
        trade = self._pick_trade(tracker, action, open_only=action.get("trade") is None)
        trade["exit"] = _to_num(action.get("exit"), "Exit price")
        if trade["exit"] < 0:
            raise ActionError("Exit price cannot be negative.")
        self._score(tracker)
        return f"Closed {trade['label']} at {trade['exit']:g} ({trade['pct']:+.1f}%)"

    def _trade_remove(self, action: dict[str, Any]) -> str:
        tracker = self._tracker()
        trade = self._pick_trade(tracker, action, open_only=False)
        tracker["trades"].remove(trade)
        self._score(tracker)
        return f"Removed trade {trade['label']}"

    def _trades_settings(self, action: dict[str, Any]) -> str:
        tracker = self._tracker(create=True)
        tracker["show_dollars"] = bool(action.get("show_dollars"))
        return "Trades now show " + ("dollars and percent" if tracker["show_dollars"] else "percent only")

    # ---- custom widgets (designs Claude made, shown in a locked frame) -------

    def _custom_show(self, action: dict[str, Any]) -> str:
        design = self.library.find(action.get("template"))
        if design is None:
            raise ActionError(f"There is no saved widget called “{action.get('template')}”.")
        if design.get("pending"):
            raise ActionError(f"“{design['name']}” is waiting for you to approve it in the control panel.")
        for widget in self.widgets.values():
            if widget["kind"] == "custom" and widget["template"] == design["id"]:
                widget["visible"] = True
                if action.get("fresh"):
                    widget["data"] = copy.deepcopy(design.get("default_data") or {})
                return f"Showing “{widget['title']}”"
        title = _clean_text(action.get("title") or design["name"])
        widget = {
            "id": self._new_id(title),
            "kind": "custom",
            "title": title,
            "slot": self._slot(action.get("slot") or DEFAULT_SLOT["custom"]),
            "visible": True,
            "template": design["id"],
            "data": copy.deepcopy(design.get("default_data") or {}),
        }
        self.widgets[widget["id"]] = widget
        return f"Added “{title}”"

    def revert_design(self, ref: Any, to: str) -> str:
        """Go back to an earlier look of a custom widget, exactly as it was. Instant and free."""
        try:
            design = self.library.items.get(self.find(ref, "custom")["template"])
        except ActionError:
            design = self.library.find(ref)
        if design is None or design.get("pending"):
            raise ActionError(f"There is no custom widget called “{ref}”.")
        history = list(design.get("history") or [])
        if not history:
            raise ActionError(f"“{design['name']}” has no earlier look to go back to.")
        target, rest = (history[0], []) if to == "original" else (history[-1], history[:-1])
        self.replace_design(design["id"], target, history=rest)
        which = "its original look" if to == "original" else "its previous look"
        self._undo[-1]["label"] = did = f"Put “{design['name']}” back to {which}"
        return did

    def replace_design(self, old_id: str, design: dict[str, Any], history: list | None = None) -> str:
        """Swap a saved design for a new version of itself. Numbers on screen carry over. Can be undone."""
        old = self.library.items.get(old_id)
        if old is None:
            raise ActionError("That saved widget no longer exists.")
        before = copy.deepcopy(self.widgets)
        fresh = {k: v for k, v in design.items() if k not in ("pending", "replaces", "id")}
        fresh["name"] = old["name"]
        if history is None:
            # Remember earlier looks: always the very first one, plus the latest few.
            history = list(old.get("history") or []) + [{k: v for k, v in old.items() if k not in ("history", "id")}]
            history = history[:1] + history[1:][-5:]
        fresh["history"] = history
        self.library.save(fresh)
        defaults = fresh.get("default_data") or {}
        for widget in self.widgets.values():
            if widget["kind"] == "custom" and widget["template"] == old_id:
                kept = {k: v for k, v in widget.get("data", {}).items() if k in defaults}
                widget["data"] = {**copy.deepcopy(defaults), **kept}
        did = f"Changed the look of “{old['name']}”"
        self.push_undo({"label": did, "widgets": before, "design": old})
        self._save()
        return did

    def _custom_data(self, action: dict[str, Any]) -> str:
        widget = self._widget(action, "custom")
        changes = action.get("data")
        if not isinstance(changes, dict) or not changes:
            raise ActionError("Nothing to change.")
        merged = {**widget["data"], **changes}
        try:
            size = len(json.dumps(merged, allow_nan=False))
        except (TypeError, ValueError):
            raise ActionError("That data can't be shown.") from None
        if size > MAX_DATA:
            raise ActionError("That is too much data for one widget.")
        widget["data"] = merged
        shown = ", ".join(f"{k} = {json.dumps(v)[:40]}" for k, v in list(changes.items())[:4])
        return f"“{widget['title']}”: {shown}"

    def _custom_knob(self, action: dict[str, Any]) -> str:
        """Turn one knob on a designed widget. Instant, free, and undoable."""
        from .looks import clean_knobs, knob_value, knob_values, step

        widget = self._widget(action, "custom")
        knobs = clean_knobs(self.library.items.get(widget["template"], {}).get("knobs"))
        if not knobs:
            raise ActionError(f"“{widget['title']}” has nothing adjustable. Ask for the change and it will be redesigned.")
        wanted = str(action.get("knob") or "").strip().lower()
        matches = [k for k in knobs if k["key"] == wanted or k["label"].lower() == wanted] or [
            k for k in knobs if wanted and (wanted in k["label"].lower() or wanted in k["key"].replace("_", " "))]
        if len(matches) != 1:
            raise ActionError(f"“{widget['title']}” can adjust: " + ", ".join(k["label"] for k in knobs) + ".")
        knob = matches[0]
        values = dict(widget.get("knob_values") or {})
        value = action.get("value")
        word = str(value).strip().lower() if isinstance(value, str) else ""
        if action.get("reset") or word == "reset":
            values.pop(knob["key"], None)
            widget["knob_values"] = values
            return f"“{widget['title']}”: {knob['label']} back to how it was designed"
        if knob["type"] == "number" and word in ("bigger", "more", "up", "larger", "higher", "smaller", "less", "down", "lower"):
            new = step(knob, knob_values(knobs, values)[knob["key"]], word in ("bigger", "more", "up", "larger", "higher"))
        else:
            new = knob_value(knob, value)
        values[knob["key"]] = new
        widget["knob_values"] = values
        shown = ("on" if new else "off") if knob["type"] == "toggle" else (f"{new:g}" if isinstance(new, float) else (new or "the theme's colour"))
        return f"“{widget['title']}”: {knob['label']} is now {shown}"

    def set_theme(self, preset: Any = None, accent: Any = None, second: Any = None) -> str:
        """Change the colours every widget is drawn in. Can be undone."""
        from .looks import theme

        before = self.theme
        self.theme = theme(preset, accent, second, current=self.theme)
        did = f"Theme is now {self.theme['name']}" + (f" (accent {self.theme['accent']})" if self.theme["name"] == "your own" else "")
        self.push_undo({"label": did, "widgets": copy.deepcopy(self.widgets), "theme": before or {}})
        self._save()
        return did

    def _theme_variables(self) -> dict[str, str]:
        from .looks import theme_variables

        return theme_variables(self.theme)

    def _custom_forget(self, action: dict[str, Any]) -> str:
        design = self.library.find(action.get("template"))
        if design is None:
            raise ActionError("That saved widget no longer exists.")
        self._deleted_design = self.library.delete(design["id"])
        for key in [k for k, w in self.widgets.items() if w["kind"] == "custom" and w["template"] == design["id"]]:
            del self.widgets[key]
        return f"Deleted saved widget “{design['name']}”"
