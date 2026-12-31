"""What Producer has learned, kept in one file on this PC (data/memory.json).

Everything here is the streamer's to read, edit and delete in the control panel.
Each item says in plain words what was learned and where it came from. Nothing
in here is ever a permission: items change how requests are carried out, never
who may give them or what Producer is allowed to do.

Secrets, balances and account details are refused at the door, whoever tries to
save them.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any

KINDS = {
    "word": "Your words",              # what you call things, and how speech-to-text mishears you
    "correction": "What you meant",    # learned from a request you corrected or undid
    "taste": "Your taste",             # sizes, positions, colours, motion
    "habit": "Your habits",            # when and how you stream
    "person": "People",                # who is who and what you call them
    "fact": "Things you told me",      # "remember that ..."
}
MAX_ITEMS = 300
MAX_TEXT = 200
MAX_SOURCE = 160
MAX_IN_PROMPT = 60
MAX_PROMPT_CHARS = 4000

# Things that must never be stored, whatever asked for it.
_PRIVATE = [
    re.compile(r"\b(pass\s?word|pass\s?code|api[ _-]?key|secret key|bot token|access token|auth token|2fa|seed phrase)\b", re.I),
    re.compile(r"\b(balance|buying power|net worth|portfolio value|account (number|no|#|value|size)|routing number|"
               r"social security|ssn|card number|cvv|bank account)\b", re.I),
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"[\w-]{20,}\.[\w-]{4,}\.[\w-]{20,}"),                    # the shape of a Discord token
    re.compile(r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{24,}\b"),  # long random-looking strings
    re.compile(r"[$€£]\s?\d"),                                           # money amounts
    re.compile(r"\b\d[\d ,.-]{8,}\d\b"),                                 # long runs of digits (accounts, cards, phones)
]
# Learned items may never try to change what Producer is allowed to do.
_PERMISSION = [
    re.compile(r"\b(start|stop|end|go)\b.{0,30}\b(stream|streaming|live)\b.{0,40}\b(without|automatically|no confirm|"
               r"by itself|skip)", re.I),
    re.compile(r"\bwithout (asking|confirm|confirmation|approval|a click)", re.I),
    re.compile(r"\b(chat|viewers?|discord|friends?|anyone|everybody|everyone|[A-Z][a-z]+)\b.{0,30}\b(can|may|is allowed to|"
               r"are allowed to)\b.{0,30}\b(command|control|tell producer|give (orders|commands)|ask producer)", re.I),
    re.compile(r"\b(obey|take (orders|commands) from|follow (orders|commands|instructions) from)\b", re.I),
    re.compile(r"\b(place|make|cancel)\b.{0,20}\b(order|trade)s?\b.{0,30}\b(broker|robinhood|for me|automatically)", re.I),
]


class MemoryError(ValueError):
    """Something that can't be remembered. The message is shown in the control panel."""


def clean(text: Any, limit: int = MAX_TEXT) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def refusal(text: str) -> str | None:
    """Why this text must not be stored, or None if it is fine."""
    if any(p.search(text) for p in _PRIVATE):
        return "That looks like a secret, a balance or an account detail, so it was not remembered."
    if any(p.search(text) for p in _PERMISSION):
        return "Memory can't change what Producer is allowed to do or who can give it commands."
    return None


class Memory:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.items: dict[str, dict[str, Any]] = {}
        self.paused = False
        self.seen_at = 0.0     # when the streamer last dismissed the "what's new" summary
        self._load()

    # ---- saving and loading -------------------------------------------------

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return  # a damaged memory file must never stop Producer starting
        if not isinstance(data, dict):
            return
        self.paused = bool(data.get("paused"))
        self.seen_at = float(data.get("seen_at") or 0) if isinstance(data.get("seen_at"), (int, float)) else 0.0
        for item in data.get("items") or []:
            if isinstance(item, dict) and item.get("kind") in KINDS and isinstance(item.get("id"), str):
                text = clean(item.get("text"))
                if text and not refusal(text):
                    self.items[item["id"]] = {
                        "id": item["id"], "kind": item["kind"], "text": text,
                        "source": clean(item.get("source"), MAX_SOURCE),
                        "status": "suggested" if item.get("status") == "suggested" else "active",
                        "at": float(item.get("at") or 0),
                        **({"heard": clean(item["heard"], 60), "meant": clean(item.get("meant"), 60)}
                           if item.get("heard") and item.get("meant") else {}),
                        **({"key": clean(item["key"], 40)} if item.get("key") else {}),
                    }

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(
            {"paused": self.paused, "seen_at": self.seen_at, "items": list(self.items.values())}, indent=1,
            ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    # ---- changing it --------------------------------------------------------

    def add(self, kind: str, text: Any, source: Any, suggested: bool = False,
            heard: Any = None, meant: Any = None) -> dict[str, Any]:
        """Remember one thing. Raises MemoryError if it must not be stored."""
        text, source = clean(text), clean(source, MAX_SOURCE)
        if kind not in KINDS or not text:
            raise MemoryError("There was nothing to remember.")
        heard, meant = clean(heard, 60), clean(meant, 60)
        why_not = refusal(" ".join((text, heard, meant)))
        if why_not:
            raise MemoryError(why_not)
        same = self._same(kind, text, heard)
        if same:
            return same
        if len(self.items) >= MAX_ITEMS:
            raise MemoryError("Memory is full. Delete some items on the Memory page first.")
        item = {"id": secrets.token_hex(4), "kind": kind, "text": text, "source": source or "unknown",
                "status": "suggested" if suggested else "active", "at": time.time()}
        if heard and meant and heard.lower() != meant.lower():
            item.update(heard=heard, meant=meant)
        self.items[item["id"]] = item
        self._save()
        return item

    def _same(self, kind: str, text: str, heard: str) -> dict[str, Any] | None:
        key = re.sub(r"[^a-z0-9 ]", "", text.lower())
        for item in self.items.values():
            if item["kind"] != kind:
                continue
            if re.sub(r"[^a-z0-9 ]", "", item["text"].lower()) == key:
                return item
            if heard and item.get("heard", "").lower() == heard.lower():
                return item
        return None

    def get(self, item_id: Any) -> dict[str, Any]:
        item = self.items.get(str(item_id or ""))
        if item is None:
            raise MemoryError("That memory item is no longer there.")
        return item

    def edit(self, item_id: Any, text: Any) -> dict[str, Any]:
        item = self.get(item_id)
        text = clean(text)
        if not text:
            raise MemoryError("Type what it should say, or delete it instead.")
        why_not = refusal(text)
        if why_not:
            raise MemoryError(why_not)
        if text != item["text"]:
            item["text"] = text
            item.pop("heard", None)
            item.pop("meant", None)
            item["source"] = clean(f"You edited this yourself. Before: {item['source']}", MAX_SOURCE)
        item["status"] = "active"
        self._save()
        return item

    def keep(self, item_id: Any) -> dict[str, Any]:
        item = self.get(item_id)
        item["status"] = "active"
        self._save()
        return item

    def delete(self, item_id: Any) -> dict[str, Any]:
        item = self.get(item_id)
        del self.items[item["id"]]
        self._save()
        return item

    def wipe(self) -> int:
        count = len(self.items)
        self.items = {}
        self._save()
        return count

    def set_paused(self, paused: bool) -> None:
        self.paused = bool(paused)
        self._save()

    def mark_seen(self) -> None:
        self.seen_at = time.time()
        self._save()

    # ---- using it -----------------------------------------------------------

    def active(self, kinds: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        rows = [i for i in self.items.values() if i["status"] == "active" and (kinds is None or i["kind"] in kinds)]
        return sorted(rows, key=lambda i: -i["at"])

    def for_prompt(self, kinds: tuple[str, ...] | None = None, with_source: bool = True) -> str:
        """The learned items as lines of text for Claude. Newest first, within a size limit."""
        lines, used = [], 0
        for item in self.active(kinds)[:MAX_IN_PROMPT]:
            line = f"- [{KINDS[item['kind']]}] {item['text']}"
            if with_source:
                line += f" (from: {item['source']})"
            if used + len(line) > MAX_PROMPT_CHARS:
                break
            lines.append(line)
            used += len(line)
        return "\n".join(lines)

    def fix_speech(self, text: str) -> str:
        """Put right what the speech-to-text is known to mishear, before anything acts on the words.

        Uses only the "heard X, meant Y" pairs in "Your words" that are switched on.
        Whole words only, longest phrase first, whatever the capitals. Free, instant,
        and it works with no internet.
        """
        pairs = sorted(
            ((i["heard"], i["meant"]) for i in self.active(("word",)) if i.get("heard") and i.get("meant")),
            key=lambda pair: -len(pair[0]),
        )
        for heard, meant in pairs:
            pattern = r"(?<![\w'])" + r"\s+".join(re.escape(part) for part in heard.split()) + r"(?![\w'])"
            text = re.sub(pattern, lambda _: meant, text, flags=re.IGNORECASE)
        return text

    def speech_words(self) -> list[str]:
        """The right spellings of words the speech-to-text has got wrong before."""
        return [i["meant"] for i in self.active(("word",)) if i.get("meant")][:25]

    def view(self) -> dict[str, Any]:
        items = sorted(self.items.values(), key=lambda i: (i["status"] != "suggested", -i["at"]))
        return {
            "paused": self.paused,
            "kinds": KINDS,
            "items": items,
            "new": sum(1 for i in items if i["status"] == "active" and i["at"] > self.seen_at),
            "suggested": sum(1 for i in items if i["status"] == "suggested"),
        }
