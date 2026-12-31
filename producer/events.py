"""One place where everything that happens is noted as a named event.

"The stream started", "the scene changed to BRB", "a warning went up". Parts
of Producer announce what happened here, and other parts listen for the
events they care about. The last few hundred are kept in memory, which is
what lets Producer say why it did something and, later, sum up a stream.

Events are facts, never commands: an event can only be listened to by code
that is part of Producer, and what a listener may do is decided by that code.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from typing import Any, Callable

log = logging.getLogger("producer.events")
KEEP = 400


class Events:
    def __init__(self, now: Callable[[], float] = time.time) -> None:
        self.now = now
        self.recent: deque[dict[str, Any]] = deque(maxlen=KEEP)
        self._listeners: list[tuple[str, Callable[[dict[str, Any]], Any]]] = []

    def on(self, name: str, listener: Callable[[dict[str, Any]], Any]) -> None:
        """Listen for one event by name, or a family with a star: "stream.*"."""
        self._listeners.append((name, listener))

    def announce(self, name: str, **details: Any) -> dict[str, Any]:
        event = {"name": name, "at": self.now(), **details}
        self.recent.append(event)
        for wanted, listener in list(self._listeners):
            if wanted == name or (wanted.endswith("*") and name.startswith(wanted[:-1])):
                try:
                    listener(event)
                except Exception:
                    # One listener going wrong must not stop the others, or whoever announced it.
                    log.warning("A listener for %s failed", name, exc_info=True)
        return event

    def since(self, seconds: float, prefix: str = "") -> list[dict[str, Any]]:
        cutoff = self.now() - seconds
        return [e for e in self.recent if e["at"] >= cutoff and e["name"].startswith(prefix)]
