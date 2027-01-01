"""Undo the last update. Stands alone on purpose: it uses nothing from Producer itself,
so it still works when a bad update has left Producer unable to start.

start.bat runs this when Producer stops with an error before a fresh update has been
confirmed as working. The "Go back to the previous version" button runs it too.

What it does, from the notes the updater left in data/update/journal.json:
  1. puts back every file the update replaced (kept in data/update/previous),
  2. removes the files the update added,
  3. puts back the files the update removed,
  4. records which version is installed again, and that the newer one was undone.

It never touches .env, data (other than data/update), .venv or .git.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

PROTECTED = {".env", "data", ".venv", ".git"}


def _safe(root: Path, name: object) -> Path | None:
    if not isinstance(name, str) or not name or "\\" in name or ":" in name or name.startswith("/"):
        return None
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts) or parts[0].lower() in PROTECTED:
        return None
    return root.joinpath(*parts)


def roll_back(root: Path, why: str = "") -> str:
    """Returns a plain line saying what happened. Safe to call when there is nothing to undo."""
    folder = root / "data" / "update"
    try:
        journal = json.loads((folder / "journal.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        (folder / "pending").unlink(missing_ok=True)
        return "There is no earlier version to go back to."
    if not isinstance(journal, dict):
        return "There is no earlier version to go back to."
    previous = folder / "previous"
    for name in journal.get("added") or []:
        target = _safe(root, name)
        if target is not None:
            target.unlink(missing_ok=True)
    restored = 0
    for name in list(journal.get("replaced") or []) + list(journal.get("removed") or []):
        target, kept = _safe(root, name), _safe(previous, name)
        if target is None or kept is None or not kept.is_file():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".old")
        shutil.copy2(kept, tmp)
        os.replace(tmp, target)
        restored += 1
    before = journal.get("before") if isinstance(journal.get("before"), dict) else {}
    tmp = folder / "installed.tmp"
    tmp.write_text(json.dumps(before, indent=1), encoding="utf-8")
    os.replace(tmp, folder / "installed.json")
    note = {"undone": journal.get("sha"), "when": time.time(), "why": why[:200]}
    (folder / "rolled_back.json").write_text(json.dumps(note), encoding="utf-8")
    (folder / "pending").unlink(missing_ok=True)
    (folder / "journal.json").unlink(missing_ok=True)
    return f"Went back to the previous version ({restored} files put back)."


if __name__ == "__main__":
    print(roll_back(Path(__file__).resolve().parent, " ".join(sys.argv[1:]) or "Producer did not start after the update"))
