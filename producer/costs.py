"""The cost meter: what each feature has spent on Claude, this month and since Producer started.

Figures are worked out from the token counts Claude reports with each answer and
Anthropic's published prices, so they are close estimates, not the bill itself.
Only totals are kept (data/costs.json): no requests, no pictures, no text.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

# US dollars per million tokens (input, output), from Anthropic's pricing page.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-opus-5-6": (4.00, 20.00),
}
# Reading from the prompt cache costs this fraction of the input price.
CACHE_READ = {"claude-haiku-5-5": 0.1, "claude-sonnet-5-6": 0.05, "claude-opus-5-6": 0.05}

FEATURES = {
    "requests": "Spoken and typed requests",
    "designing": "Designing and restyling widgets",
    "checking": "Checking new designs on stream",
    "watching": "Watching the stream",
    "recap": "Titles and a post for a finished stream (only when you ask)",
    "trackers": "Trackers (background listening)",
    "learning": "Learning from your sessions",
}
# What Producer does by itself. These pause when the monthly limit is reached;
# things the streamer asks for directly never do.
AUTOMATIC = {"watching", "trackers", "learning", "checking"}
MAX_MONTHS = 12


def price_of(response: Any) -> float:
    """The estimated cost of one answer from Claude, in dollars."""
    model = getattr(response, "model", "") or ""
    # An unrecognised model is counted at the dearest rate, so the total never reads low.
    price_in, price_out = PRICES.get(model, PRICES["claude-opus-5-6"])
    usage = response.usage
    written = getattr(usage, "cache_creation_input_tokens", 0) or 0
    detail = getattr(usage, "cache_creation", None)
    hour = (getattr(detail, "ephemeral_1h_input_tokens", 0) or 0) if detail is not None else 0
    hour = min(hour, written) if isinstance(hour, (int, float)) else 0
    tokens_in = (
        usage.input_tokens
        + (written - hour) * 1.25
        + hour * 2.0
        + (getattr(usage, "cache_read_input_tokens", 0) or 0) * CACHE_READ.get(model, 0.1)
    )
    return (tokens_in * price_in + usage.output_tokens * price_out) / 1_000_000


class Costs:
    def __init__(self, path: Path | None = None, now=time.time) -> None:
        self.path = path
        self.now = now
        self.months: dict[str, dict[str, dict[str, float]]] = {}
        self.session: dict[str, dict[str, float]] = {}
        self.limit: float | None = None
        self.session_limit: float | None = None     # the most to spend in one run of Producer (one stream)
        self.paused = lambda: False                  # set by the server: True while "pause everything" is on
        self._load()

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        limit = data.get("limit")
        self.limit = float(limit) if isinstance(limit, (int, float)) and not isinstance(limit, bool) and limit > 0 else None
        per_run = data.get("session_limit")
        self.session_limit = float(per_run) if isinstance(per_run, (int, float)) and not isinstance(per_run, bool) and per_run > 0 else None
        for month, features in (data.get("months") or {}).items():
            if isinstance(features, dict):
                self.months[str(month)] = {
                    name: {"usd": float(row.get("usd") or 0), "calls": int(row.get("calls") or 0)}
                    for name, row in features.items() if isinstance(row, dict)
                }

    def _save(self) -> None:
        if not self.path:
            return
        for old in sorted(self.months)[:-MAX_MONTHS]:
            del self.months[old]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"limit": self.limit, "session_limit": self.session_limit, "months": self.months}, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def _month(self) -> str:
        return time.strftime("%Y-%m", time.localtime(self.now()))

    def add(self, feature: str, response: Any) -> float:
        usd = price_of(response)
        for book in (self.months.setdefault(self._month(), {}), self.session):
            row = book.setdefault(feature, {"usd": 0.0, "calls": 0})
            row["usd"] += usd
            row["calls"] += 1
        self._save()
        return usd

    def month_total(self) -> float:
        return sum(row["usd"] for row in self.months.get(self._month(), {}).values())

    def set_limit(self, limit: float | None) -> None:
        self.limit = limit if limit and limit > 0 else None
        self._save()

    def set_session_limit(self, limit: float | None) -> None:
        self.session_limit = limit if limit and limit > 0 else None
        self._save()

    def session_total(self) -> float:
        return sum(row["usd"] for row in self.session.values())

    @property
    def over_limit(self) -> bool:
        return self.limit is not None and self.month_total() >= self.limit

    @property
    def over_session(self) -> bool:
        return self.session_limit is not None and self.session_total() >= self.session_limit

    def allowed(self, feature: str) -> bool:
        """False for the things Producer does by itself once a limit is reached, or while everything is paused.

        What the streamer asks for directly is never stopped here.
        """
        return not (feature in AUTOMATIC and (self.over_limit or self.over_session or self.paused()))

    def view(self) -> dict[str, Any]:
        month = self.months.get(self._month(), {})
        names = list(FEATURES) + sorted(set(month) | set(self.session) - set(FEATURES))
        rows = [
            {"feature": name, "label": FEATURES.get(name, name), "automatic": name in AUTOMATIC,
             "month": round(month.get(name, {}).get("usd", 0.0), 4),
             "session": round(self.session.get(name, {}).get("usd", 0.0), 4),
             "calls": int(month.get(name, {}).get("calls", 0))}
            for name in dict.fromkeys(names)
        ]
        return {
            "rows": rows,
            "month_total": round(self.month_total(), 4),
            "session_total": round(sum(r["usd"] for r in self.session.values()), 4),
            "limit": self.limit,
            "over_limit": self.over_limit,
            "session_limit": self.session_limit,
            "over_session": self.over_session,
        }
