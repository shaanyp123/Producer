"""Widget state: what is on the overlay, the undo history and the activity log.

Everything here is local. Nothing in this file talks to the internet, so
widgets keep working when the connection drops.
"""

from __future__ import annotations

import copy
import json
import os
import re
import time
from collections import deque
from pathlib import Path
from typing import Any

SLOTS = (
    "top-left",
    "top-center",
    "top-right",
    "bottom-left",
    "bottom-center",
    "bottom-right",
)
MAX_UNDO = 50
MAX_LOG = 100
MAX_TITLE = 40
MAX_ITEMS = 6


class ActionError(ValueError):
    """A request that cannot be carried out. The message is shown to the user."""


def _clean_text(value: Any, fallback: str = "") -> str:
    text = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    return text[:MAX_TITLE] or fallback


def _to_int(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ActionError(f"{name} must be a whole number.")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ActionError(f"{name} must be a whole number.") from None
    return max(-999_999, min(999_999, number))


class Store:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.widgets: dict[str, dict[str, Any]] = {}
        self._undo: list[dict[str, Any]] = []
        self.log: deque[dict[str, Any]] = deque(maxlen=MAX_LOG)
        self._load()

    # ---- saving and loading -------------------------------------------------

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            widgets = data.get("widgets", {})
            if isinstance(widgets, dict):
                self.widgets = widgets
        except (OSError, ValueError):
            # A damaged save file should never stop the stream tools starting.
            self.widgets = {}

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"widgets": self.widgets}, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    # ---- views --------------------------------------------------------------

    def overlay_view(self) -> dict[str, Any]:
        """What the stream sees: visible widgets only, nothing private."""
        return {
            "type": "state",
            "widgets": [w for w in self.widgets.values() if w.get("visible", True)],
        }

    def panel_view(self) -> dict[str, Any]:
        return {
            "type": "state",
            "widgets": list(self.widgets.values()),
            "log": list(self.log),
            "undo": self._undo[-1]["label"] if self._undo else None,
            "slots": list(SLOTS),
        }

    # ---- activity log -------------------------------------------------------

    def add_log(self, did: str, source: str = "panel", heard: str | None = None) -> None:
        self.log.appendleft(
            {"time": time.time(), "source": source, "heard": heard, "did": did}
        )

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
        self.push_undo({"label": did, "widgets": before})
        self._save()
        return did

    def _handlers(self):
        return {
            "widget.create": self._create,
            "widget.update": self._update,
            "widget.remove": self._remove,
            "counter.add": self._counter_add,
            "counter.set": self._counter_set,
        }

    # ---- undo ---------------------------------------------------------------
    # Each entry has a "label" and either "widgets" (an earlier copy of the
    # widgets to put back) or "obs" (an OBS action that reverses the change).

    def push_undo(self, entry: dict[str, Any]) -> None:
        self._undo.append(entry)
        del self._undo[:-MAX_UNDO]

    def pop_undo(self) -> dict[str, Any]:
        if not self._undo:
            raise ActionError("Nothing to undo.")
        return self._undo.pop()

    def restore(self, widgets: dict[str, dict[str, Any]]) -> None:
        self.widgets = widgets
        self._save()

    def _widget(self, action: dict[str, Any], kind: str | None = None) -> dict[str, Any]:
        widget = self.widgets.get(str(action.get("id")))
        if widget is None:
            raise ActionError("That widget no longer exists.")
        if kind and widget["kind"] != kind:
            raise ActionError(f"That widget is not a {kind}.")
        return widget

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

    def _create(self, action: dict[str, Any]) -> str:
        if action.get("kind") != "counter":
            raise ActionError("Only counters can be created so far.")
        title = _clean_text(action.get("title"))
        if not title:
            raise ActionError("Give the counter a name.")
        labels = action.get("items") or []
        if not isinstance(labels, list):
            raise ActionError("Counter parts must be a list.")
        labels = [_clean_text(label) for label in labels][:MAX_ITEMS]
        labels = [label for label in labels if label]
        # One unnamed number by default; several named ones for things like W / L.
        items = [{"label": label, "value": 0} for label in labels] or [{"label": "", "value": 0}]
        widget_id = self._new_id(title)
        self.widgets[widget_id] = {
            "id": widget_id,
            "kind": "counter",
            "title": title,
            "slot": self._slot(action.get("slot", "top-left")),
            "visible": True,
            "items": items,
        }
        return f"Added counter “{title}”"

    def _update(self, action: dict[str, Any]) -> str:
        widget = self._widget(action)
        done = []
        if "title" in action:
            title = _clean_text(action["title"])
            if not title:
                raise ActionError("The name cannot be empty.")
            widget["title"] = title
            done.append(f"renamed to “{title}”")
        if "slot" in action:
            widget["slot"] = self._slot(action["slot"])
            done.append(f"moved to {widget['slot'].replace('-', ' ')}")
        if "visible" in action:
            widget["visible"] = bool(action["visible"])
            done.append("shown" if widget["visible"] else "hidden")
        if not done:
            raise ActionError("Nothing to change.")
        return f"“{widget['title']}” {', '.join(done)}"

    def _remove(self, action: dict[str, Any]) -> str:
        widget = self._widget(action)
        del self.widgets[widget["id"]]
        return f"Removed “{widget['title']}”"

    def _item(self, widget: dict[str, Any], action: dict[str, Any]) -> dict[str, Any]:
        index = _to_int(action.get("item", 0), "Counter part")
        if not 0 <= index < len(widget["items"]):
            raise ActionError("That counter part does not exist.")
        return widget["items"][index]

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
