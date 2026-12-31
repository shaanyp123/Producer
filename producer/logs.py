"""A small log file for when something goes wrong, with secrets taken out before anything is written.

Producer used to write nothing down, so a problem that happened mid-stream left
no trace. This keeps the last few megabytes of warnings and errors in
data/logs/producer.log. Nothing in it is sent anywhere.

Every line passes through `scrub` first: the values in .env (keys, tokens,
passwords), anything shaped like a key, and your Windows user name in paths
are replaced before the line reaches the file.
"""

from __future__ import annotations

import logging
import os
import re
import socket
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

SECRET_NAMES = ("KEY", "TOKEN", "PASSWORD", "SECRET")
_SHAPES = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),                              # Anthropic keys
    re.compile(r"\b[A-Za-z0-9_\-]{23,28}\.[A-Za-z0-9_\-]{6}\.[A-Za-z0-9_\-]{27,}"),  # Discord bot tokens
    re.compile(r"\b(?:ghp|gho|github_pat)_[A-Za-z0-9_]{20,}"),             # GitHub tokens
    re.compile(r"(?i)\b(authorization|x-api-key)\s*[:=]\s*\S+(?:\s+\S+)?"),
]
_HOME = re.compile(r"(?i)\b([A-Z]:[\\/]+Users[\\/]+)[^\\/\s\"']+")


def scrub(text: str) -> str:
    """The same text with anything secret or personal replaced."""
    text = str(text)
    for name, value in os.environ.items():
        if len(value) >= 6 and any(part in name.upper() for part in SECRET_NAMES):
            text = text.replace(value, f"[{name} hidden]")
    for shape in _SHAPES:
        text = shape.sub("[hidden]", text)
    return _HOME.sub(lambda match: match.group(1) + "you", text)


class _Scrubbed(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return scrub(super().format(record))


def start(folder: Path) -> Path | None:
    """Begin writing warnings and errors to data/logs/producer.log. Returns the file, or None if it can't be written."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "producer.log"
        handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    except OSError:
        return None
    handler.setFormatter(_Scrubbed("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    logging.getLogger("producer").setLevel(logging.INFO)

    def uncaught(kind, error, trace) -> None:
        logging.getLogger("producer").error("Something went wrong that nothing caught", exc_info=(kind, error, trace))
        sys.__excepthook__(kind, error, trace)

    sys.excepthook = uncaught
    threading.excepthook = lambda args: logging.getLogger("producer").error(
        "Something went wrong in the background", exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
    return path


def tail(path: Path | None, lines: int = 200) -> list[str]:
    """The last lines of the log, scrubbed again on the way out."""
    if not path:
        return []
    try:
        return [scrub(line) for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]]
    except OSError:
        return []


def already_running(port: int) -> bool:
    """True if something (almost certainly another Producer) is already answering on our address."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False
