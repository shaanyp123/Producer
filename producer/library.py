"""Saved custom widgets: designs Claude made on request, kept for reuse.

Each one is a small file in data/widgets/. A design is only ever shown inside
a locked frame on the overlay (see web/overlay.js), never run by this program.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

MAX_HTML = 60_000
MAX_DATA = 4_000


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:40]


class Library:
    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder
        self.items: dict[str, dict[str, Any]] = {}
        if folder and folder.exists():
            for path in sorted(folder.glob("*.json")):
                try:
                    item = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(item, dict) and isinstance(item.get("html"), str):
                        self.items[path.stem] = item
                except (OSError, ValueError):
                    continue

    def find(self, name: Any) -> dict[str, Any] | None:
        key = slug(name)
        if key in self.items:
            return self.items[key]
        close = [item for k, item in self.items.items() if key and (key in k or k in key)]
        return close[0] if len(close) == 1 else None

    def save(self, item: dict[str, Any]) -> dict[str, Any]:
        key = slug(item["name"])
        if not key:
            raise ValueError("The widget needs a name.")
        item = {**item, "id": key}
        self.items[key] = item
        if self.folder:
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.folder / f"{key}.tmp"
            tmp.write_text(json.dumps(item, indent=2), encoding="utf-8")
            os.replace(tmp, self.folder / f"{key}.json")
        return item

    def delete(self, key: str) -> dict[str, Any] | None:
        item = self.items.pop(key, None)
        if item and self.folder:
            (self.folder / f"{key}.json").unlink(missing_ok=True)
        return item

    def view(self) -> list[dict[str, Any]]:
        return [
            {"id": key, "name": item["name"], "description": item.get("description", ""),
             "pending": bool(item.get("pending"))}
            for key, item in self.items.items()
        ]
